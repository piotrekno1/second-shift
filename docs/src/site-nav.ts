// Links shared by the landing page header and the docs header.
export const github = 'https://github.com/piotrekno1/second-shift';

export interface NavLink {
  label: string;
  href: string;
  external?: boolean;
}

export const docsLink: NavLink = { label: 'Docs', href: '/docs/overview/' };

export const siteLinks: NavLink[] = [
  { label: 'Catalog', href: '/docs/skill-catalog/' },
  { label: 'Releases', href: `${github}/releases`, external: true },
];
