# Development plan

1. Implemented project discovery, per-tab selection, input checks and shared rendering. Next add brand editing and project creation in the panel.
2. Added project provider settings, Gemini previews and model checks for OpenRouter. Next extract adapter interfaces for additional services.
3. Add a second speech provider and a prompt writer with a manual editing step. Compare output, latency and cost using the same sample brief. Require explicit approval for paid retries.
4. Add reusable tools for transcription, captions, audio normalization and export. Preserve prior versions when a scene changes.
5. Package a Windows runtime and validate on a clean installation.

For each provider, test configuration, timeouts, errors and cost reporting with mocks. Keep media and live credentials out of CI.
