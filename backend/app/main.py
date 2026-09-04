from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title="DDI Risk Screening API",
    description="Graph-based drug-drug interaction risk screening system",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


from app.api.routes import router as api_router

app.include_router(api_router)

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "ddi-risk-screening-backend"}


@app.get("/")
def root():
    return {"message": "DDI Risk Screening API is running. Visit /docs for API documentation."}