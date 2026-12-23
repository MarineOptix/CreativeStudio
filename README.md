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

To enable paid services, copy .env.example to .env once and set only the keys you need. Review costs before generation. Prompts and speech text are sent to the selected provider. Keep secrets out of job files, logs and commits.

## Sample workspace

- brands/passmuster defines the example brand.
- jobs/pilot-c-15s/generation.json contains editable scene prompts.
- jobs/*/job.json describes timelines, captions and local media paths.
- studio/ contains the panel, provider clients, renderer and structural checks.

No source footage, voice recordings, generated clips or final exports are distributed. Preview and rebuild actions requiring those files will be unavailable or fail until you supply matching assets. Choose a project from the panel or open /?job=g4-promotion. The panel lists missing files and checks each successful render. To add a project, copy a jobs/<folder>/job.json template into a new folder, change the ID, output path, brand and inputs, then refresh. Supply brands/<brand>/brand.json and optionally generation.json in the job directory. Set endcard_variant to default or b2b only for compatible templates. Use trusted local manifests only.

## Checks

Run `python -m unittest discover -s tests -v` after setup. Provider tests use local mocks. After rendering, run `python studio/check.py jobs/pilot-c-15s/job.json` to check the output.

See [development plan](docs/ROADMAP.md).
