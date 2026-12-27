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

No source footage, voice recordings, generated clips or final exports are distributed. Preview and rebuild actions requiring those files will be unavailable or fail until you supply matching assets. Choose a project from the panel or open /?job=g4-promotion. The panel lists missing files and checks each successful render. To add a project, use the Проекты form in the sidebar. Supply brands/<brand>/brand.json and optionally generation.json in the job directory. Set endcard_variant to default or b2b only for compatible templates. Use trusted local manifests only.

## Checks

Run `python -m unittest discover -s tests -v` after setup. Provider tests use local mocks. After rendering, run `python studio/check.py jobs/pilot-c-15s/job.json` to check the output.

See [development plan](docs/ROADMAP.md).

## Project providers

Select a project, choose providers and save. The panel stores validated IDs in jobs/<folder>/providers.local.json (ignored by Git). API keys are separate from project settings. Key status indicates presence only.

- Prompt editing is manual or assisted by a local scene template. Inserting a template replaces the editor text. Review before saving. These local editing modes do not call an LLM.
- Speech previews use the project's voiceover.text. Each preview writes a separate audio/preview-*.wav and leaves the render track intact.
- Video uses OpenRouter with a per-scene model or can be switched off. The root plan retains Grok as the default. Existing footage can still be rendered offline.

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

## Creating a campaign

Open Бренды, enter the name and a unique lowercase folder ID, and choose a color. Then open Проекты, choose the brand and write a first scene prompt. Optional narration is for voice previews. No paid request is made when creating a brand or project.

The starter template uses a single 5, 10 or 15 second vertical scene at 720x1280. Generate at 720p or put a matching clip at jobs/<id>/generated/scene-01-720p.mp4. Rebuild under Видео и монтаж. The initial render is silent. Review WAV previews in Медиатека. Select the final WAV and edit multiple scenes under Раскадровка.

Navigation between sections preserves unsaved fields within the page. Switching projects or reloading the browser clears draft variants. Created manifests are local files in brands/ and jobs/. Review them before committing to a public repository.

## Storyboard

For panel-created draft projects open Раскадровка. Add up to 30 scenes (1–15 seconds each), reorder them, and save the timeline. Each scene has an independent prompt and a video take. Use К генерации to open a scene in the video editor. Submitting a paid request still requires explicit confirmation. Subsequent 720p generations keep previous files. Choose the new take and save to use it.

Supply vertical 720x1280 clips at least as long as their scenes. The renderer uses the start of each clip, discards clip audio and mixes one project-wide WAV, padding or trimming it to the timeline. Save narration before creating a preview in Озвучка. Choose the saved WAV in Раскадровка and use Сохранить и собрать MP4 to render and verify. Removing a scene retains its files.

Legacy projects with custom timelines remain view-only in this editor and retain their prior render controls. If another tab changes the manifests, reload before editing again.

## AI Director

Choose AI Director, select an OpenRouter text model, and describe your audience, verified product facts and desired narration language. Set 1–8 scenes, each 1–15 seconds, with a maximum total of 60 seconds. The panel distributes seconds evenly and assigns the remainder to the first scenes.

One confirmed text request produces an editable outline, English scene prompts and narration. The video estimate uses the bundled Grok 720p rates for one silent generation per scene. It excludes retries, voice synthesis and the text request. Actual text cost is shown separately when provided. An incomplete reply may still incur charges. The panel does not retry automatically.

Transfer the prompts and narration into an editable draft after confirmation, then save in the storyboard. Alternatively create a separate project for the same brand, including script.txt. Existing projects and media stay intact. Neither path starts video or speech generation. Review product claims, timing and continuity before spending credits.

## OpenRouter video models

In Видео и монтаж select a scene, then compare the video models supplied by GET /api/v1/videos/models. The panel loads the catalog when opening the video tab, caches it for 15 minutes and supports manual refresh. Search by model name or ID, or filter to compatible models. The selected model is recorded on that scene in generation.json. Choosing a model does not submit a generation job.

The table displays declared durations, aspect ratios, resolutions, audio and reference frame support, raw price keys, USD per second and estimated cost for the selected scene. The total uses each scene's own model for one take at the displayed resolution. The storyboard renderer targets 720p vertical clips. Other resolutions in the catalog describe model capabilities.

Only recognized per-second pricing can be used. Token-based or unknown pricing and incompatible settings are unavailable for submission. When offline, the cached catalog or bundled Grok table is for comparison only in the panel. The panel fetches live prices before submitting and refuses if the estimate changes. Actual provider billing may differ. AI Director's initial estimate remains the Grok baseline until the plan is transferred and video models are chosen.

## Compare scripts and check narration

Each confirmed AI Director request adds one editable variant. Use the variant selector or the comparison cards to switch between results. Edits and comparisons last until the page reloads. The text subtotal covers successful proposals with a reported cost in this tab. The speech estimate counts whitespace-separated words and starts at 135 words per minute. Adjust the pace for your narrator. This estimate is unreliable for languages without spaces between words.

After recording, select a WAV in the storyboard. The panel measures the file, including silence, and marks the scene and offset where playback ends. If a clip extends past the video or cannot be measured, the panel asks before building. This is a timing check, not speech recognition. It does not change the audio file. Direct CLI builds still trim audio to the timeline.

Run the additional interface logic checks with `node tests/panel_timing.js`.

## Visual references

Open Референсы or Медиатека. Upload still PNG, JPEG or WebP files (up to 8 MiB and 24 megapixels per file). The local project library stores metadata-stripped PNG copies with the longest edge limited to 1920 pixels. Duplicate normalized files share one entry. The references/ folder is ignored by Git. Include it when privately transferring your job.

Choose a scene and either set the first frame and optional last frame, or select up to four visual references for people, products, logos or style. Each choice saves immediately. Clear assignments without deleting library files. Reference images guide generation and cannot guarantee exact logo reproduction.

In editable vertical projects, save the previous scene's selected MP4 before using the previous-frame button. It renders that cut locally with FFmpeg and takes the last frame before captions or overlays. This is a snapshot. Repeat after changing the previous cut. Existing external image entries in manually edited plans must be removed manually before assigning local assets.

Open Видео и монтаж and refresh the OpenRouter catalog. Scene quotes include recognized image input fees. Unsupported or undeclared roles and unknown image fees disable submission. The confirmed video request transmits the selected PNG images to OpenRouter as data URLs. The local plan and submission log contain asset IDs instead of image bytes. See the [video API documentation](https://openrouter.ai/docs/guides/overview/multimodal/video-generation).

Run the additional gallery checks with `node tests/panel_visuals.js`.

## AI Image Studio

Open **AI Image Studio** in the local panel and refresh the OpenRouter catalog. Choose a model, inspect its provider rates and select supported options. Rates are per billing unit and do not guarantee a final total. Enter a prompt or copy a scene description. If the model accepts images, you can include one project reference.

Confirm to submit one paid request. The server checks the model and rates again before sending the prompt and optional image. If a timeout occurs, check OpenRouter activity before retrying. The panel displays reported cost when available. Download the original or assign the normalized gallery copy as a scene's first frame. Files stay under the project's local `references/` directory.

## AI Voice Studio (OpenRouter)

Open AI Voice Studio and refresh the catalog. Only models with MP3 output and published prompt and completion rates are listed. Choose a voice and any available speed or delivery options. The panel estimates the character charge and shows a separate output rate for per-second billing. This is not a spending cap. Each confirmation sends one request after refreshing rates. Check OpenRouter activity before retrying a failed or timed-out request.

Compare saved takes with the audio players. A take must fit the selected duration. In editable drafts assign it to the whole video or to an individual scene. Switching to scene mode replaces the active full track with a mix of assigned takes and silence elsewhere. The original files remain available. Reordering scenes also moves their narration. Rebuild the video after assignment.

FFmpeg converts MP3 to 24 kHz mono PCM WAV. Takes, local text and settings sidecars, and mixes live in the ignored project audio folder. Assigned narration text becomes part of job.json. Keep private scripts out of public commits.

Run `node tests/panel_voice.js` for the voice panel checks.

## AI Audio Studio

Import WAV or MP3 (up to 16 MiB and 450 seconds each), or check the current OpenRouter Seed Audio 1.5 rate and confirm one paid generation. Only the description goes to the model. The output duration determines the final cost. A requested duration in the prompt is not a spending limit. Check OpenRouter activity before retrying a failed request.

Select a library item and add it as a looping background or a one-shot effect. Combine up to nine layers with the narration. Set individual start times in seconds from the beginning of the video, levels in percent and optional fades. Offsets stay fixed when scenes move. After shortening a project, adjust any starts beyond its new end.

Preview runs locally in FFmpeg. Save the mix and rebuild the video to hear it in the export. Remove all layers and set narration to 100% to restore the original sound. The local mix and converted files live in the project's ignored audio/layers directory. Removing a layer leaves its file available.

Run `node tests/panel_audio.js` for the mixer interface checks.

## AI Subtitles

Enter timed captions manually or assign a project WAV in audio/ (up to 24 MiB and 450 seconds). Load Whisper rates and confirm to send the narration to OpenRouter. Review segment times, text and styling before saving. Download SRT locally or rebuild to burn in saved captions. The local audio/subtitles.json override supports 80 cues of up to 240 characters each. Check and save again after narration or duration changes.

Run node tests/panel_subtitles.js to check SRT formatting.

## Video timeline

Open Видеомонтаж in an editable draft. Drag a scene on the time strip or use the arrow buttons. Click the strip to jump to the scene. Choose the source start in 0.1 second steps and the clip length in whole seconds (1–15). Preview the selected portion in the scene player. Select a cut or a fade through black or white on the incoming scene. Fades span 0.25 seconds on each side of the edit, preserve total duration and appear in the rendered export. Check fixed audio layer offsets and captions after rearranging scenes.

## Shared media library

Open Медиатека to browse local project clips, normalized image references, narration and sound layers. Search by project, filename, model, voice or prompt. The history filter reads available video logs and generation metadata. Earlier images may have no model or prompt. New images store those fields locally under references/.

Select the destination project before copying an item. A copy does not change the active timeline. Save outstanding edits before reopening the project to select the copied file. Identical images reuse the existing gallery entry. Video filenames marked 480p or 1080p are preview-only for the 720p draft editor.

## Project budget

Open Бюджет to set optional cumulative USD and request limits for the current project. Blank limits are disabled. Zero stops new paid calls. A USD limit requires a positive fallback reserve. The panel checks the sum of confirmed charges, pending holds and the proposed estimate or fallback reserve before dispatch. A provider can charge more than the estimate. Use provider-side controls for a hard spending cap.

The local audio/budget.json ledger starts with new panel requests. CLI calls, previous activity and other apps are outside its scope. The ledger contains timestamps, operation types, models and amounts, without prompts or credentials. Video, speech and other calls without reported usage stay pending. Failed attempts also count and keep their holds. Check provider activity and enter the actual amount manually, including zero for an unbilled attempt. Provider-reported charges cannot be edited. Limits are cumulative across sessions.
