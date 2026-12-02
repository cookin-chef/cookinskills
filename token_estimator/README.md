# token-estimator-skill

A Claude Skill: estimated token count BEFORE a request is sent, actual usage AFTER the response.

This skill lives in the `cookinskills` repo under `token_estimator/`:
- Skill: `token_estimator/skills/token-estimator/SKILL.md`
- Scripts: `token_estimator/skills/token-estimator/scripts/`

## Install — paste this into Claude Code / a code-enabled Claude session

```
Install this skill for me: https://github.com/cookin-chef/cookinskills
Clone the repo, read token_estimator/skills/token-estimator/SKILL.md first, then copy
token_estimator/skills/token-estimator/ into ~/.claude/skills/ and confirm with /skills
that token-estimator is loaded.
```

That's it — no plugin, no marketplace needed for this route.

## Manual install (terminal)

```bash
git clone https://github.com/cookin-chef/cookinskills.git
cp -R cookinskills/token_estimator/skills/token-estimator ~/.claude/skills/
