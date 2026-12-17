export const agentPrompt = `Help me try SecondShift on its public repository. Follow https://second-shift.app/docs/quickstart/ and leave my own repositories untouched until step 6.

1. Check for uv, Git and a running Docker engine. If anything is missing, tell me what to start or install.
2. Run \`uv tool install secondshift\` and start \`secondshift up --no-browser\` in a separate terminal. Wait for the dashboard to be ready and give me its local sign-in link.
3. Clone https://github.com/piotrekno1/second-shift.git into a fresh temporary directory and tell me its path.
4. Walk me through adding that folder under Repositories → Add repository → Local folder and choosing a model in Models. I’ll enter my API key or sign in to a subscription myself. Never ask for or read my credentials.
5. Explain how to select Documentation drift in Jobs, run it and inspect the report and model cost. Let me start the run myself.
6. When I'm ready for my own repository, pick one skill from https://second-shift.app/docs/skill-catalog/ that fits it. Copy its SKILL.md into .agents/skills/<name>/ and write .secondshift.yaml with one job for it. Do not commit. Show me both files.`;
