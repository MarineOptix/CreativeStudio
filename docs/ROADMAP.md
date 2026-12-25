# Development plan

1. Implemented project discovery, per-tab selection, input checks and shared rendering. Added sidebar navigation, project and brand creation, and per-project media browsing. Added multi-scene editing for vertical drafts. Next add editing for existing brands.
2. Added project provider settings, Gemini previews and model checks for OpenRouter. Next extract adapter interfaces for additional services.
3. Added OpenRouter script and prompt drafting with editable variants. Added OpenAI speech and local Windows previews. Added video take selection and a shared narration track.
4. Add reusable tools for transcription, captions, audio normalization and export. Preserve prior versions when a scene changes.
5. Package a Windows runtime and validate on a clean installation.

For each provider, test configuration, timeouts, errors and cost reporting with mocks. Keep media and live credentials out of CI.

AI Director supports timed proposals, local estimates and reviewed transfer to a draft or new project. Added in-tab variant comparison, adjustable reading pace, WAV timing and pre-render warnings.

Visual references: project-local images, scene frame and reference assignments, previous-cut frame extraction and capability checks implemented. Live model compatibility still needs verification.

AI Image Studio supports OpenRouter image model discovery, provider rates, confirmed single-image generation and first-frame assignment. Live provider and browser verification remain pending.

AI Voice Studio supports OpenRouter speech catalog and rate discovery, MP3 synthesis, take comparison and narration assignment to draft scenes or a whole draft. PCM-only models, live billing verification and full browser validation remain pending.

AI Audio Studio supports local MP3/WAV import, optional OpenRouter Seed Audio 1.5 generation, looping beds and timed effects. Preview and export share FFmpeg filters. Live Seed billing and visual browser validation remain pending.
