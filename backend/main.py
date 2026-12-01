import gc
import os
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from parser import parse_banco_pdf, parse_gfsis_pdf
from reconciler import reconcile_statements

app = FastAPI(title="Conciliador Bancário")

default_origins = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://conciliador-bancario-gamma.vercel.app",
    "https://cearacertificacao-conciliador.vercel.app",
]

env_origins = [
    origin.strip().rstrip("/")
    for origin in os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
]

allowed_origins = list(dict.fromkeys(default_origins + env_origins))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.api_route("/", methods=["GET", "HEAD"])
def root_healthcheck():
    return {"status": "ok", "service": "conciliador-bancario"}


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    return {"status": "ok"}


@app.post("/api/conciliar")
async def conciliar(
    gfsis_pdf: UploadFile = File(...),
    banco_pdf: UploadFile = File(...),
    ignore_tariffs: bool = Form(False),
):
    gfsis_bytes = await gfsis_pdf.read()
    gfsis_parsed = parse_gfsis_pdf(gfsis_bytes)
    del gfsis_bytes

    banco_bytes = await banco_pdf.read()
    banco_parsed = parse_banco_pdf(banco_bytes)
    del banco_bytes

    resultado = reconcile_statements(
        gfsis_data=gfsis_parsed,
        banco_data=banco_parsed,
        ignore_tariffs=ignore_tariffs,
    )
    del gfsis_parsed, banco_parsed
    gc.collect()
    return resultado