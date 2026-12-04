const fs = require('fs');
const path = require('path');

const outDir = path.join(__dirname, 'out');
console.log('[postbuild] Synchronizing static export routes in:', outDir);

// 1. Ensure GitHub Pages markers exist
fs.writeFileSync(path.join(outDir, 'CNAME'), 'getarole.in\n');
fs.writeFileSync(path.join(outDir, '.nojekyll'), '');

// 2. Ensure both {route}.html and {route}/index.html exist for clean host routing
const routes = [
  'dashboard',
  'explore',
  'matches',
  'profile',
  'preferences',
  'onboarding',
  'cover-letter',
  'crm',
  'privacy',
  'terms',
  'resume-builder',
];

for (const route of routes) {
  const dirPath = path.join(outDir, route);
  const dirIndex = path.join(dirPath, 'index.html');
  const flatHtml = path.join(outDir, `${route}.html`);

  if (fs.existsSync(dirIndex) && !fs.existsSync(flatHtml)) {
    fs.copyFileSync(dirIndex, flatHtml);
  } else if (fs.existsSync(flatHtml) && !fs.existsSync(dirIndex)) {
    fs.mkdirSync(dirPath, { recursive: true });
    fs.copyFileSync(flatHtml, dirIndex);
  }
}

// 3. Aliases: /settings -> /preferences, /candidate -> /crm
const aliases = [
  { from: 'preferences', to: 'settings' },
  { from: 'crm', to: 'candidate' },
];

for (const { from, to } of aliases) {
  const fromIndex = path.join(outDir, from, 'index.html');
  if (fs.existsSync(fromIndex)) {
    const toDir = path.join(outDir, to);
    fs.mkdirSync(toDir, { recursive: true });
    fs.copyFileSync(fromIndex, path.join(toDir, 'index.html'));
    fs.copyFileSync(fromIndex, path.join(outDir, `${to}.html`));
  }
}

// 4. Ensure 404.html exists for static hosts
const notFoundSrc = path.join(outDir, '_not-found', 'index.html');
const notFoundDest = path.join(outDir, '404.html');
if (fs.existsSync(notFoundSrc) && !fs.existsSync(notFoundDest)) {
  fs.copyFileSync(notFoundSrc, notFoundDest);
}

console.log('[postbuild] Static export post-processing complete.');
