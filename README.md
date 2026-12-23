# CreativeStudio

Local Windows workspace for producing vertical video ads. The first example is PassMuster. The panel edits generation prompts, estimates video costs and runs local assembly tools. The project includes an OpenRouter video adapter, a Gemini speech client and FFmpeg rendering.

## Quick start

Use Windows with Python 3.13 and pip. From the repository root in PowerShell run

```powershell
.\setup.ps1
python studio\make_endcard.py
python studio\app.py --port 8765
```

Open http://127.0.0.1:8765 or use Start-Studio.bat after setup. Keep the panel on localhost. No credentials are needed to inspect the sample plan.

On Windows, use Ключи API in the panel. Alternatively copy .env.example to .env once and set only the keys you need. Review costs before generation. Prompts and speech text are sent to the selected provider. Keep secrets out of job files, logs and commits.

## Sample workspace

- brands/passmuster defines the example brand.
- jobs/pilot-c-15s/generation.json contains editable scene prompts.
- jobs/*/job.json describes timelines, captions and local media paths.
- studio/ contains the panel, provider clients, renderer and structural checks.

No source footage, voice recordings, generated clips or final exports are distributed. Preview and rebuild actions requiring those files will be unavailable or fail until you supply matching assets. Choose a project from the panel or open /?job=g4-promotion. The panel lists missing files and checks each successful render. To add a project, copy a jobs/<folder>/job.json template into a new folder, change the ID, output path, brand and inputs, then refresh. Supply brands/<brand>/brand.json and optionally generation.json in the job directory. Set endcard_variant to default or b2b only for compatible templates. Use trusted local manifests only.

## Checks

Run `python -m unittest discover -s tests -v` after setup. Provider tests use local mocks. After rendering, run `python studio/check.py jobs/pilot-c-15s/job.json` to check the output.

See [development plan](docs/ROADMAP.md).

## Project providers

Select a project, choose providers and save. The panel stores validated IDs in jobs/<folder>/providers.local.json (ignored by Git). API keys are separate from project settings. Key status indicates presence only.

- Prompt editing is manual or assisted by a local scene template. Inserting a template replaces the editor text. Review before saving. These local editing modes do not call an LLM.
- Speech previews use the project's voiceover.text. Each preview writes a separate audio/preview-*.wav and leaves the render track intact.
- Video uses OpenRouter with the supported Grok plan or can be switched off. Quotes and submission require the matching model. Existing footage can still be rendered offline.

These controls apply to the local panel. Standalone provider CLI tools retain their own options. New models require matching adapters and pricing support.

## AI Prompt Studio

Load the OpenRouter catalog on demand or type a model ID from deepseek, openai, anthropic, google or x-ai. Choose a timed script, English scene prompt or revision. Only the brief and task instruction are sent after confirmation. A 1600-token output cap is not a dollar limit. Actual cost appears when returned. No automatic retries.

Compare editable variants in the tab. Copy one into the brief or the current scene and save that scene explicitly. Reloading clears drafts. Only the last successful model ID is remembered in browser storage per project URL.

## Speech options

Choose the provider and a compatible voice, then save. Windows uses the default installed SAPI voice locally with Windows PowerShell. No key or cloud call is required. Gemini uses GEMINI_API_KEY and OpenAI gpt-4o-mini-tts uses OPENAI_API_KEY. Both cloud options require confirmation before sending text and can incur charges. Check your selected voice, pronunciation and timing before using a take. Disclose AI-generated narration to listeners.

## Credential management

Start the local panel on 127.0.0.1. Open Ключи API to save, replace or remove credentials for OpenRouter, Gemini and OpenAI. Changes apply across projects in the running panel. The endpoint returns source and presence only. Saving does not validate keys with a provider or incur charges.

The panel protects each saved value with Windows current-user DPAPI in %LOCALAPPDATA%/CreativeStudio/keys. It loads these values into its process environment at startup. Other processes running as your Windows user may also access them. Use a trusted account and trusted local project files only.

Priority is panel storage, then launch environment, then .env. Removing a panel entry restores the startup fallback, if present. It does not revoke a provider key. Restart after editing .env. Standalone CLI processes launched separately still require environment variables or .env.
