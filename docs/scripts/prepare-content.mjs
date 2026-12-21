import { readFile, readdir, mkdir, writeFile, copyFile, cp } from 'node:fs/promises';

const root = new URL('../', import.meta.url);
const output = new URL('../src/content/docs/docs/', import.meta.url);
const publicScreenshots = new URL('../public/screenshots/', import.meta.url);
const publicImages = new URL('../public/images/', import.meta.url);
await mkdir(output, { recursive: true });
await mkdir(publicScreenshots, { recursive: true });
for (const asset of ['secondshift-mark.svg', 'secondshift-wordmark.svg', 'favicon.svg', 'apple-touch-icon.png', 'fonts']) {
  await cp(new URL(`../../dashboard/public/${asset}`, import.meta.url), new URL(`../public/${asset}`, import.meta.url), { recursive: true });
}
for (const asset of ['og.png', 'og.mp4']) {
  await copyFile(new URL(`../src/assets/${asset}`, import.meta.url), new URL(`../public/${asset}`, import.meta.url));
}
await mkdir(new URL('../public/media/', import.meta.url), { recursive: true });
await copyFile(new URL('../src/assets/ci-fixer-walkthrough.jpg', import.meta.url), new URL('../public/media/ci-fixer-walkthrough.jpg', import.meta.url));
await copyFile(new URL('../src/assets/demo-video.jpg', import.meta.url), new URL('../public/media/demo-video.jpg', import.meta.url));
const files = (await readdir(root)).filter((name) => name.endsWith('.md'));
for (const name of files) {
  let body = await readFile(new URL(name, root), 'utf8');
  const heading = body.match(/^# (.+)\n/);
  const title = heading?.[1] ?? name.replace(/\.md$/, '').replaceAll('-', ' ');
  if (heading) body = body.slice(heading[0].length).trimStart();
  body = body.replace(/^\[README\][^\n]*\n\n/, '');
  body = body.replace(/\]\((?:\.\/)?([\w-]+)\.md(#[^)]*)?\)/g, (_, slug, hash = '') => `](/docs/${slug}/${hash})`);
  body = body.replace(/\]\(\.\.\/examples\/README\.md\)/g, '](/docs/skill-catalog/)');
  body = body.replace(/\]\(\.\.\/CHANGELOG\.md(#[^)]*)?\)/g, (_, hash = '') => `](/docs/changelog/${hash})`);
  body = body.replace(/\]\(\.\.\/README\.md(#[^)]*)?\)/g, (_, hash = '') => `](https://github.com/piotrekno1/second-shift/blob/main/README.md${hash})`);
  body = body.replace(/\]\(\.\.\/([^)]*)\)/g, (_, path) => `](https://github.com/piotrekno1/second-shift/blob/main/${path})`);
  body = body.replace(/\]\(screenshots\//g, '](/screenshots/');
  body = body.replace(/\]\(images\//g, '](/images/');
  await writeFile(new URL(name, output), `---\ntitle: ${JSON.stringify(title)}\n---\n\n${body}`);
}
// The skill catalog page comes from examples/README.md. Example links point at
// their folders on GitHub, and docs links stay on the site.
const catalog = await readFile(new URL('../examples/README.md', root), 'utf8');
const catalogHeading = catalog.match(/^# (.+)\n/);
let catalogBody = catalogHeading ? catalog.slice(catalogHeading[0].length).trimStart() : catalog;
catalogBody = catalogBody.replace(/\]\(\.\.\/docs\/([\w-]+)\.md(#[^)]*)?\)/g, (_, slug, hash = '') => `](/docs/${slug}/${hash})`);
catalogBody = catalogBody.replace(/\]\(([\w-]+)\/README\.md\)/g, (_, name) => `](https://github.com/piotrekno1/second-shift/tree/main/examples/${name})`);
await writeFile(new URL('skill-catalog.md', output), `---\ntitle: ${JSON.stringify(catalogHeading?.[1] ?? 'Skill catalog')}\n---\n\n${catalogBody}`);
await cp(new URL('../screenshots/', import.meta.url), publicScreenshots, { recursive: true });
await cp(new URL('../images/', import.meta.url), publicImages, { recursive: true });
// The changelog page comes from CHANGELOG.md, which lists releases newest
// first. An empty Unreleased section is left out. Guide links stay on the
// site, and other repository links point at GitHub.
const changelog = await readFile(new URL('../CHANGELOG.md', root), 'utf8');
const releaseSections = changelog.slice(changelog.indexOf('\n## ') + 1)
  .replace(/^## Unreleased\n\s*(?=## )/, '')
  .replace(/\]\(docs\/([\w-]+)\.md(#[^)]*)?\)/g, (_, slug, hash = '') => `](/docs/${slug}/${hash})`)
  .replace(/\]\((?!https?:|#|\/)([^)]*)\)/g, (_, path) => `](https://github.com/piotrekno1/second-shift/blob/main/${path})`)
  .trim();
const changelogIntro = 'Each stable release, newest first. Its wheel and install steps are on [GitHub releases](https://github.com/piotrekno1/second-shift/releases), which also hold the notes for alphas, betas and release candidates.';
await writeFile(new URL('changelog.md', output), `---\ntitle: "Changelog"\ndescription: "What changed in each stable SecondShift release, newest first."\ntableOfContents:\n  maxHeadingLevel: 2\n---\n\n${changelogIntro}\n\n${releaseSections}\n`);
