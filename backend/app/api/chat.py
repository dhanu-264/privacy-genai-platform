"""OpenAI-compatible chat completions and the document summarisation workflow."""
import io

from fastapi import APIRouter, File, Request, UploadFile

from ..core.authentication import CurrentPrincipal
from ..errors import APIError
from ..privacy.output_guard import strip_credit_decisions
from ..schemas.chat import ChatRequest
from ..services.pipeline import complete, execute

router = APIRouter(tags=["inference"])


@router.post("/v1/chat/completions")
async def chat_completions(request: Request):
    async def handler(run):
        body = await run.admit(ChatRequest)
        return await complete(run, body, [
            {"role": "system" if m.role == "developer" else m.role, "content": m.text} for m in body.messages])
    return await execute(request, "chat.completion", handler)


@router.get("/v1/models")
async def list_models(request: Request, principal=CurrentPrincipal):
    from sqlalchemy import select

    from ..database import ModelEntry, RateLimitConfig
    async with request.app.state.db.session() as s:
        tenant = principal.tenant_id or request.headers.get("x-tenant-id")
        limits = await s.get(RateLimitConfig, tenant) if tenant else None
        allowed = limits.allowed_models if limits else []
        rows = (await s.execute(select(ModelEntry).where(ModelEntry.enabled.is_(True)))).scalars()
        return {"object": "list", "data": [
            {"id": m.name, "object": "model", "owned_by": "local", "simulated": m.backend == "demo",
             "default": m.is_default}
            for m in rows if m.backend in request.app.state.router.backends
            and (not allowed or m.name in allowed)]}


SYSTEM = """You summarise loan application documents for bank staff. Use these headings:
Applicant overview, Employment information, Income overview, Loan amount requested,
Existing liabilities, Risk indicators, Missing documentation, Suggested follow-up checks.
Use only facts in the document. Keep any angle-bracket placeholder tokens exactly as written.
Never approve, reject or recommend a credit decision."""


def extract_text(filename: str, data: bytes) -> str:
    """Extraction happens in memory; the upload is never written to disk by the gateway."""
    suffix = filename.lower().rsplit(".", 1)[-1]
    try:
        if suffix == "txt":
            return data.decode("utf-8")
        if suffix == "pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            return "\n".join(p.extract_text() or "" for p in reader.pages[:20])
        if suffix == "docx":
            import zipfile

            from docx import Document
            if sum(i.file_size for i in zipfile.ZipFile(io.BytesIO(data)).infolist()) > 20_000_000:
                raise APIError(413, "document_too_large", "Document expands beyond the limit")
            doc = Document(io.BytesIO(data))
            cells = [" | ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows]
            return "\n".join([p.text for p in doc.paragraphs] + cells)
    except APIError:
        raise
    except Exception:
        raise APIError(400, "unreadable_document", "The document could not be read") from None
    raise APIError(415, "unsupported_document", "Upload a .txt, .pdf or .docx file")


@router.post("/v1/documents/loan-summary")
async def loan_summary(request: Request, file: UploadFile = File(...), model: str = "default"):
    class Body:
        @staticmethod
        def model_validate(_):
            return ChatRequest(model=model[:80] or "default", temperature=0.1,
                               messages=[{"role": "user", "content": "-"}])

    async def handler(run):
        body = await run.admit(Body)
        data = await file.read()
        with run.timer.stage("text_extraction"):
            text = extract_text(file.filename or "", data).strip()
        if not text:
            raise APIError(400, "empty_document", "No text could be extracted (scanned images are not OCRed)")
        flags = []

        def no_decisions(output):
            cleaned, removed = strip_credit_decisions(output)
            flags.append(removed)
            return cleaned

        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": "Loan application document:\n" + text}]
        return await complete(run, body, messages, post=no_decisions)

    return await execute(request, "loan.summary", handler)
