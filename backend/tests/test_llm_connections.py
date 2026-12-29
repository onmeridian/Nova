"""A user's own model connections: keys encrypted, endpoints public only."""

import socket
import unittest
from unittest import mock

import bson
from cryptography.fernet import Fernet

from nova.llm import connections, net_guard
from nova.secrets import key_vault
from nova.settings import settings
from tests.fake_users import USER, FakeUsers

def fake_dns(host, port, *a, **k):
    """IP literals resolve to themselves; every name resolves to a public address."""
    ip = host if host.replace(".", "").isdigit() else "93.184.216.34"
    return [(socket.AF_INET, 1, 6, "", (ip, port or 443))]


def resolves_to(ip):
    return lambda host, port, *a, **k: [(socket.AF_INET, 1, 6, "", (ip, port or 443))]


class NetGuardTests(unittest.TestCase):
    def test_internal_addresses_are_refused(self):
        bad = ["http://api.example.com", "https://user:pw@example.com", "https://127.0.0.1", "https://localhost",
               "https://10.0.0.5", "https://169.254.169.254", "https://[::1]", "https://[::ffff:127.0.0.1]",
               "https://100.64.0.1", "ftp://example.com", "https://", "example.com"]
        for url in bad:
            with self.subTest(url=url), self.assertRaises(net_guard.UnsafeEndpoint):
                net_guard.check_public_https(url)
        with self.assertRaises(net_guard.UnsafeEndpoint):
            net_guard.check_public_https("https://looks-public.example.com", resolve=resolves_to("192.168.1.2"))

    def test_public_address_is_accepted_and_normalised(self):
        url = net_guard.check_public_https("https://api.example.com/v1/", resolve=resolves_to("93.184.216.34"))
        self.assertEqual(url, "https://api.example.com/v1")

    def test_unresolvable_host_is_refused(self):
        def fail(*a, **k):
            raise socket.gaierror("no such host")

        with self.assertRaises(net_guard.UnsafeEndpoint):
            net_guard.check_public_https("https://nope.invalid", resolve=fail)


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.users = FakeUsers()
        for patcher in (mock.patch.object(connections, "get_users_collection", lambda: self.users),
                        mock.patch.object(key_vault, "get_users_collection", lambda: self.users),
                        mock.patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", Fernet.generate_key().decode()),
                        mock.patch.object(key_vault, "_fernet", None),
                        mock.patch.object(net_guard.socket, "getaddrinfo", fake_dns)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def doc(self):
        return self.users.docs[bson.ObjectId(USER)]

    async def add(self, **kw):
        base = dict(connection_id=None, provider="anthropic", label="Mine", endpoint="", api_version="",
                    models=["claude-sonnet-4"], key="sk-ant-SECRET-7f2c")
        base.update(kw)
        return await connections.save_connection(USER, **base)

    async def test_saved_key_is_encrypted_and_not_in_connection(self):
        conn = await self.add()
        self.assertEqual((conn.provider, conn.models, conn.key_hint), ("anthropic", ["claude-sonnet-4"], "••••7f2c"))
        self.assertNotIn("SECRET", repr(self.doc()))
        self.assertNotIn("SECRET", repr(conn))
        self.assertEqual(await connections.connection_key(USER, conn.id), "sk-ant-SECRET-7f2c")
        self.assertEqual([c.id for c in await connections.list_connections(USER)], [conn.id])

    async def test_edit_without_key_keeps_it(self):
        conn = await self.add()
        edited = await self.add(connection_id=conn.id, label="Renamed", key=None)
        self.assertEqual((edited.id, edited.label, edited.key_hint), (conn.id, "Renamed", "••••7f2c"))
        self.assertEqual(await connections.connection_key(USER, conn.id), "sk-ant-SECRET-7f2c")

    async def test_delete_removes_key(self):
        conn = await self.add()
        await connections.delete_connection(USER, conn.id)
        self.assertEqual(await connections.list_connections(USER), [])
        self.assertEqual(self.doc().get("credentials", {}), {})
        with self.assertRaises(KeyError):
            await connections.delete_connection(USER, conn.id)

    async def test_invalid_connections_are_refused(self):
        for kw in (dict(provider="ollama"), dict(key=""), dict(key=None), dict(label="  "),
                   dict(provider="azure_openai", endpoint=""), dict(models=[]),
                   dict(provider="openai_compatible", endpoint="https://127.0.0.1"),
                   dict(connection_id="AAAAAAAAAAAA")):
            with self.subTest(kw=kw), self.assertRaises((ValueError, KeyError)):
                await self.add(**kw)
        self.assertEqual(await connections.list_connections(USER), [])

    async def test_legacy_azure_credentials_become_one_connection(self):
        for name, value in (("AZURE_OPENAI_ENDPOINT", "https://me.openai.azure.com"),
                            ("AZURE_OPENAI_API_KEY", "legacy-key-9999"),
                            ("AZURE_OPENAI_DEPLOYMENT_NAME", "my-gpt")):
            await key_vault.set_credential(USER, name, value)
        first = await connections.list_connections(USER)
        again = await connections.list_connections(USER)
        self.assertEqual(len(first), 1)
        self.assertEqual([c.id for c in again], [first[0].id])
        self.assertEqual((first[0].provider, first[0].label, first[0].models, first[0].key_hint),
                         ("azure_openai", "Azure OpenAI", ["my-gpt"], "••••9999"))
        self.assertIsNotNone(await key_vault.get_credential(USER, "AZURE_OPENAI_API_KEY"))
        await connections.delete_connection(USER, first[0].id)
        self.assertEqual(await connections.list_connections(USER), [])  # not imported again


if __name__ == "__main__":
    unittest.main()
