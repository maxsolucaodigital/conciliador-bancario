from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from parser import parse_banco_pdf, parse_gfsis_pdf
from reconciler import reconcile_statements

app = FastAPI(title="Conciliador Bancário GFSIS x Sicredi")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/api/conciliar")
async def conciliar(
    gfsis_pdf: UploadFile = File(...),
    banco_pdf: UploadFile = File(...),
    ignore_tariffs: bool = Form(False),
):
    gfsis_bytes = await gfsis_pdf.read()
    banco_bytes = await banco_pdf.read()

    gfsis_parsed = parse_gfsis_pdf(gfsis_bytes)
    banco_parsed = parse_banco_pdf(banco_bytes)

    resultado = reconcile_statements(
        gfsis_data=gfsis_parsed,
        banco_data=banco_parsed,
        ignore_tariffs=ignore_tariffs,
    )
    return resultado