# Local Ollama inference

The current private workspace uses `AI_PROVIDER=ollama` and `skilledhat-llama3.2:3b`, a local profile of the already installed `llama3.2:3b` weights. It does not select the installed cloud-tagged model. `backend/Ollama.Modelfile` sets a 32,768-token context for tool instructions and history. The tested Mac has 32 GB RAM; smaller machines may need a smaller context/model.

The host endpoint is `http://localhost:11434/v1`. Docker services use `http://host.docker.internal:11434/v1` through the private live-provider compose override. No network exposure of the Ollama listener was added. The server must be running when the backend needs inference.

Create the profile using `ollama create skilledhat-llama3.2:3b -f backend/Ollama.Modelfile`. This uses existing Llama weights; install/pull `llama3.2:3b` first on a new computer. Set `AI_PROVIDER=ollama` in `backend/.env`. The API, worker, beat and migration service read this provider selection from the environment. The same setting applies to chat, enrichment, research, email generation and discovery qualification.

Provider validation only permits local HTTP hosts for Ollama, rejects `:cloud` model tags, selects `OLLAMA_MODEL`, and replaces the model client's API key with the ignored dummy value `ollama`. Existing cloud credentials remain stored but are unused by inference. A stopped Ollama service causes a visible provider error; there is no automatic cloud fallback.

The chatbot continues to use LangChain and LangGraph. The small local model uses grammar-constrained JSON planning, converted into the same validated read/proposal tools, instead of relying on its native function-call formatting. Human confirmations, draft revisions, unsubscribe checks and the delivery-disable setting are unchanged. Responses identify **Local Ollama** separately from the deterministic **Local test mode**.

Local inference has no Groq/OpenAI per-token API charge. It uses the Mac's memory, GPU/CPU and electricity. Apify discovery and other external services retain their own charges. A 3B local model can be less accurate than a larger cloud model; review drafts and source records.

Verified on 13 December 2026: local model generation, LangGraph database reads and the email-generation agent passed. Backend regression: 157 tests passed; Angular: 27 tests passed. Ollama-specific tests cover local endpoint selection, rejection of cloud endpoints/tags, structured read/proposal/answer conversion and zero cloud-token cost estimation.
