# Development plan

1. Implemented project discovery, per-tab selection, input checks and shared rendering. Next add brand editing and project creation in the panel.
2. Added project provider settings, Gemini previews and model checks for OpenRouter. Next extract adapter interfaces for additional services.
3. Added OpenRouter script and prompt drafting with editable variants. Added OpenAI speech and local Windows previews. Next add take selection for final renders.
4. Add reusable tools for transcription, captions, audio normalization and export. Preserve prior versions when a scene changes.
5. Package a Windows runtime and validate on a clean installation.

For each provider, test configuration, timeouts, errors and cost reporting with mocks. Keep media and live credentials out of CI.
