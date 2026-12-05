# prompts/

Versioned prompt files for the LLM-backed agents (Part B: ideation, validators, critic,
scorer fallback). Every service image copies this folder to `/app/prompts/`
(see `services/_template/Dockerfile`), and M13 `GET /registry` lists every file here with its
version and the git SHA baked in at build time.

Conventions:
- One file per prompt, e.g. `ideator.v1.md`, `skeptic.v1.md`; bump the version in the file
  name (or a `version:` header) when the wording changes, so traces and the registry show
  which prompt produced a result.
- Prompts never contain secrets or user data.
- The LLM never decides the verdict (M11 is pure code); prompts ask for evidence ids that
  exist in M6, otherwise the agent abstains.
