// A prompt for a coding agent that installs SecondShift and drafts a first
// job. Steps that need a person, like model keys and tokens, stay with them.
export const agentPrompt = `Set up SecondShift and draft a first job for this repository.
Docs: https://second-shift.app/llms-small.txt

1. Check that Docker and uv are installed. If either is missing, stop and tell me.
2. Run \`uv tool install secondshift\`. Start \`secondshift up --no-browser\` in the background or a separate terminal, because it keeps running. Wait until \`secondshift status\` shows the dashboard address, then give me the sign-in link it printed. \`secondshift login\` prints a new one.
3. Ask me to sign in, add this repository under Repositories → Add repository → Local folder, and add a model API key or a Claude Code or Codex subscription under Models. Never ask for, read or handle the key yourself.
4. Ask me to create a token under the account menu → Connect your agent, and to run the setup it shows. Then use the SecondShift MCP tools. If they don't appear, ask me to restart this session.
5. Read this repository and pick one skill from https://second-shift.app/docs/skill-catalog/ that fits it. Copy its SKILL.md into .agents/skills/<name>/ and write .secondshift.yaml with one job for it. Check the file with the check_manifest tool and fix any errors. Do not commit. Show me both files.`;
