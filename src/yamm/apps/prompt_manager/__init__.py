"""Parse, store and manage prompts from the JSON sidecars next to generated images.

The thumbnail viewer hosts the API (:func:`yamm.apps.prompt_manager.api.create_router`)
and runs imports as jobs; ``yamm-prompts-import`` does the same from the command line.
"""
