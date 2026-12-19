// The skills, models, tools, delivery targets, coding agents and sandbox backends
// SecondShift works with, as the landing pages list them.
import githubIcon from './assets/brands/github.svg';
import sentryIcon from './assets/brands/sentry.svg';
import anthropicIcon from './assets/brands/anthropic.svg';
import openRouterIcon from './assets/brands/openrouter.svg';
import discordIcon from './assets/brands/discord.svg';
import grafanaIcon from './assets/brands/grafana.svg';
import datadogIcon from './assets/brands/datadog.svg';
import pagerDutyIcon from './assets/brands/pagerduty.svg';
import wildEdgeIcon from './assets/brands/wildedge.svg';
import openAiIcon from './assets/brands/openai.svg';
import slackIcon from './assets/brands/slack.svg';
import teamsIcon from './assets/brands/microsoftteams.svg';
import fireworksIcon from './assets/brands/fireworks.svg';
import togetherIcon from './assets/brands/together.svg';
import basetenIcon from './assets/brands/baseten.svg';
import coreWeaveIcon from './assets/brands/coreweave.svg';
import nebiusIcon from './assets/brands/nebius.svg';

export const stackRows = [
  { label: 'Skills', href: '/docs/skills/', brands: [
    { name: 'SKILL.md' },
    { name: 'npx skills' },
    { name: 'APM' },
  ] },
  { label: 'Models', href: '/docs/models/', brands: [
    { name: 'OpenAI', icon: openAiIcon.src, color: '#ededed' },
    { name: 'Anthropic', icon: anthropicIcon.src, color: '#ededed' },
    { name: 'OpenRouter', icon: openRouterIcon.src, color: '#ededed' },
    { name: 'Fireworks', icon: fireworksIcon.src, color: '#9b6bff' },
    { name: 'Together AI', icon: togetherIcon.src, color: '#3d8bff' },
    { name: 'Baseten', icon: basetenIcon.src, color: '#19e76e' },
    { name: 'CoreWeave', icon: coreWeaveIcon.src, fullColor: true, wide: true },
    { name: 'Nebius', icon: nebiusIcon.src, color: '#e1ff4f' },
  ] },
  { label: 'Tools', href: '/docs/connections/#connect-any-mcp-server', showMcpSetup: true, brands: [
    { name: 'GitHub', icon: githubIcon.src, color: '#ededed' },
    { name: 'Sentry', icon: sentryIcon.src, color: '#9b83c2' },
    { name: 'Grafana', icon: grafanaIcon.src, color: 'linear-gradient(#fbca0a, #f46800)' },
    { name: 'Datadog', icon: datadogIcon.src, color: '#9d73db' },
    { name: 'PagerDuty', icon: pagerDutyIcon.src, color: '#06ac38' },
    { name: 'WildEdge', icon: wildEdgeIcon.src, fullColor: true, wide: true },
  ] },
  { label: 'Delivery', href: '/docs/repository-configuration/#deliver-reports-to-a-webhook', brands: [
    { name: 'Slack', icon: slackIcon.src, fullColor: true },
    { name: 'Discord', icon: discordIcon.src, color: '#5865f2' },
    { name: 'Teams', icon: teamsIcon.src, color: '#7b83eb' },
  ] },
  { label: 'Agents', href: '/docs/mcp/', brands: [
    { name: 'Claude Code', icon: anthropicIcon.src, color: '#ededed' },
    { name: 'Codex', icon: openAiIcon.src, color: '#ededed' },
  ] },
  { label: 'Sandbox backends', href: '/docs/sandbox-backends/', brands: [
    { name: 'Docker + gVisor' },
    { name: 'Namespace' },
    { name: 'E2B' },
  ] },
];
