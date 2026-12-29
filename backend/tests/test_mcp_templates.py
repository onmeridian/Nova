"""The connectors everyone sees without adding them."""

from nova.tools.catalog.capability_seed import build_mcp_templates


def test_the_common_connectors_come_pre_listed():
    templates = {record.name: record for record, _ in build_mcp_templates()}
    for name in ("GitHub", "Notion", "Atlassian", "Google Drive", "Linear", "Supabase", "Canva", "Figma",
                 "Vercel", "Granola", "Metricool", "vidIQ"):
        assert templates[name].spec["endpoint_ref"].startswith("https://"), name
        assert templates[name].spec["purpose"] == "template"
    assert len({record.capability_id for record, _ in build_mcp_templates()}) == len(templates)
