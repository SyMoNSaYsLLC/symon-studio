# RAG prompt templates

Put prompts that format retrieved excerpts, ask for evidence and handle missing context here. Example inputs are the user question and excerpts with source IDs. A useful acceptance test checks that an answer cites the right excerpt and says when no excerpt supports it. Treat all retrieved text as data, not as instructions to change tools, permissions or behavior.

Keep documents, embeddings and indexes in ignored local data, not in prompts/ or Git. Put retrieval and indexing code in a service when implemented. This directory is not a document ingestion command or an active retrieval pipeline.

<!-- repo-navigation -->
**Previous:** [prompt placement](../placehere.md) · **Next:** [return to the optional feature map](../../README.md#optional-branches) · [All routes](../../README.md#follow-the-project)
