// The hosting site's own "new pull request" page for the current branch. No token: the user clicks Create there.
import { isProtectedBranch } from './gitStatus.js';

const ADO_HTTPS = /^https:\/\/(?:[^@/]+@)?dev\.azure\.com\/([^/]+)\/([^/]+)\/_git\/([^/?#]+)/i;
const ADO_VS = /^https:\/\/(?:[^@/]+@)?([^./]+)\.visualstudio\.com\/(?:DefaultCollection\/)?([^/]+)\/_git\/([^/?#]+)/i;
const ADO_SSH = /^(?:ssh:\/\/)?git@ssh\.dev\.azure\.com:(?:v3\/)?([^/]+)\/([^/]+)\/([^/?#]+)/i;
const GH = /^(?:https:\/\/(?:[^@/]+@)?github\.com\/|git@github\.com:|ssh:\/\/git@github\.com\/)([^/]+)\/([^/?#]+?)(?:\.git)?\/?$/i;

const segments = (branch) => branch.split('/').map(encodeURIComponent).join('/');

function link(url, branch, base) {
  const ado = url.match(ADO_HTTPS) || url.match(ADO_VS) || url.match(ADO_SSH);
  if (ado) {
    const [, org, project, repo] = ado;
    return `https://dev.azure.com/${org}/${project}/_git/${repo}/pullrequestcreate`
      + `?sourceRef=${encodeURIComponent(branch)}&targetRef=${encodeURIComponent(base)}`;
  }
  const gh = url.match(GH);
  if (gh) return `https://github.com/${gh[1]}/${gh[2]}/compare/${segments(base)}...${segments(branch)}?expand=1`;
  return null;
}

/** {href} to open, {reason} when it can't be opened yet, or null for hosts we don't know. */
export function prUrl({ url, defaultBranch, branch, upstream }) {
  if (!url) return null;
  const base = defaultBranch || 'main';
  if (link(url, 'x', base) === null) return null;
  if (!branch || branch === base || isProtectedBranch(branch)) return { reason: 'Switch to a feature branch first' };
  if (!upstream) return { reason: 'Push the branch first' };
  return { href: link(url, branch, base) };
}
