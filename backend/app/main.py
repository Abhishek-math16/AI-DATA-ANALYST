import os
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from google import genai
import truststore
truststore.inject_into_ssl()
# 1. Load .env FIRST so JWT, Gemini, TCS, and Langfuse keys are available on import
load_dotenv()

from backend.app.core.database import init_db
from backend.app.api.auth import router as auth_router
from backend.app.api.datasets import router as datasets_router
from backend.app.api.analysis import router as analysis_router
from backend.app.api.export import router as export_router
from backend.app.api.monitor import router as monitor_router
from backend.app.api.conversations import router as conversations_router
from backend.app.api.trust_assurance import router as trust_assurance_router

# 2. Initialize FastAPI app
app = FastAPI(title="Agentic Business Analyst API", version="1.0.0")

# 3. Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 4. Initialize SQLite tables (users, user_sessions, session_history, agent_traces, llm_call_logs, system_config)
init_db()

# 5. Register all routers AFTER `app` is created
app.include_router(auth_router)
app.include_router(datasets_router)
app.include_router(analysis_router)
app.include_router(export_router)
app.include_router(monitor_router)
app.include_router(conversations_router)
app.include_router(trust_assurance_router)


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "Agentic Business Analyst Backend"}


@app.get("/health/gemini")
def test_gemini():
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "your_gemini_api_key_here":
        raise HTTPException(status_code=500, detail="GEMINI_API_KEY not configured in .env")

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
            contents="Reply with exactly: Agentic Business Analyst Engine Online.",
        )
        return {"gemini_response": response.text.strip()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
