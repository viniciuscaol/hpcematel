"""Central pública de downloads e administração dos arquivos (ADMIN)."""
import logging
import mimetypes
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.authorization import exigir_papel
from app.config import settings
from app.database.helpdesk_db import get_helpdesk_db
from app.models.download import DownloadArquivo
from app.services.contato_service import PAPEL_ADMIN, PAPEL_TECNICO
from app.templates_config import templates
from app.routers.auth import limiter

logger = logging.getLogger(__name__)
router = APIRouter(tags=["downloads"])
ADMIN = exigir_papel(PAPEL_ADMIN, PAPEL_TECNICO)

# Instaladores, pacotes compactados, imagens de mídia e documentação.
EXTENSOES_PERMITIDAS = {
    ".exe", ".msi", ".msix", ".zip", ".7z", ".rar", ".pdf", ".iso", ".cab",
}
TAMANHO_MAXIMO = 250 * 1024 * 1024
TAMANHO_BLOCO = 1024 * 1024


def _diretorio_downloads() -> Path:
    caminho = Path(settings.anexos_dir) / "downloads"
    caminho.mkdir(parents=True, exist_ok=True)
    return caminho


def _nome_seguro(nome: str) -> str:
    nome = Path(nome.replace("\\", "/")).name
    nome = re.sub(r"[^\w.() -]", "_", nome, flags=re.UNICODE).strip(" .")
    return nome[:255] or "arquivo"


def _formatar_tamanho(valor: int) -> str:
    tamanho = float(valor)
    for unidade in ("B", "KB", "MB", "GB"):
        if tamanho < 1024 or unidade == "GB":
            return f"{tamanho:.1f} {unidade}" if unidade != "B" else f"{int(tamanho)} B"
        tamanho /= 1024
    return f"{tamanho:.1f} GB"


@router.get("/download")
async def pagina_download(
    request: Request,
    busca: str = "",
    categoria: str = "",
    db: AsyncSession = Depends(get_helpdesk_db),
):
    consulta = select(DownloadArquivo).where(DownloadArquivo.ativo.is_(True))
    if busca.strip():
        termo = f"%{busca.strip()}%"
        consulta = consulta.where(or_(
            DownloadArquivo.titulo.ilike(termo),
            DownloadArquivo.descricao.ilike(termo),
            DownloadArquivo.nome_original.ilike(termo),
            DownloadArquivo.categoria.ilike(termo),
        ))
    if categoria.strip():
        consulta = consulta.where(DownloadArquivo.categoria == categoria.strip())
    arquivos = (await db.execute(consulta.order_by(DownloadArquivo.categoria, DownloadArquivo.titulo))).scalars().all()
    categorias = (await db.execute(
        select(DownloadArquivo.categoria).where(DownloadArquivo.ativo.is_(True))
        .distinct().order_by(DownloadArquivo.categoria)
    )).scalars().all()
    return templates.TemplateResponse("downloads/index.html", {
        "request": request, "arquivos": arquivos, "categorias": categorias,
        "busca": busca, "categoria_selecionada": categoria,
        "formatar_tamanho": _formatar_tamanho, "ocultar_rodape_padrao": True,
    })


@router.get("/download/{arquivo_id}")
async def baixar_arquivo(arquivo_id: int, db: AsyncSession = Depends(get_helpdesk_db)):
    arquivo = await db.get(DownloadArquivo, arquivo_id)
    if not arquivo or not arquivo.ativo:
        raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
    caminho = _diretorio_downloads() / arquivo.nome_armazenado
    if not caminho.is_file():
        logger.error("Arquivo de download %s não encontrado no armazenamento.", arquivo_id)
        raise HTTPException(status_code=404, detail="O arquivo não está disponível no momento.")
    await db.execute(
        update(DownloadArquivo).where(DownloadArquivo.id == arquivo_id)
        .values(total_downloads=DownloadArquivo.total_downloads + 1)
    )
    await db.commit()
    return FileResponse(
        caminho, media_type=arquivo.tipo_mime or "application/octet-stream",
        filename=arquivo.nome_original,
    )


@router.get("/admin/downloads")
async def admin_downloads(
    request: Request, usuario: dict = Depends(ADMIN),
    db: AsyncSession = Depends(get_helpdesk_db),
):
    arquivos = (await db.execute(
        select(DownloadArquivo).order_by(DownloadArquivo.atualizado_em.desc(), DownloadArquivo.id.desc())
    )).scalars().all()
    return templates.TemplateResponse("downloads/admin.html", {
        "request": request, "usuario": usuario, "arquivos": arquivos,
        "formatar_tamanho": _formatar_tamanho,
    })


@router.post("/admin/downloads")
@limiter.limit("10/minute")
async def criar_download(
    request: Request,
    usuario: dict = Depends(ADMIN),
    db: AsyncSession = Depends(get_helpdesk_db),
    titulo: str = Form(..., min_length=2, max_length=150),
    descricao: str = Form(""),
    categoria: str = Form(..., min_length=2, max_length=80),
    plataforma: str = Form(""),
    versao: str = Form(""),
    arquivo: UploadFile = File(...),
):
    nome_original = _nome_seguro(arquivo.filename or "")
    extensao = Path(nome_original).suffix.lower()
    if extensao not in EXTENSOES_PERMITIDAS:
        raise HTTPException(400, "Tipo de arquivo não permitido. Envie EXE, MSI, ZIP, 7Z, RAR, ISO, CAB ou PDF.")
    nome_armazenado = f"{uuid.uuid4().hex}{extensao}"
    destino = _diretorio_downloads() / nome_armazenado
    tamanho = 0
    try:
        with destino.open("wb") as saida:
            while bloco := await arquivo.read(TAMANHO_BLOCO):
                tamanho += len(bloco)
                if tamanho > TAMANHO_MAXIMO:
                    raise HTTPException(413, "O arquivo excede o limite de 250 MB.")
                saida.write(bloco)
        if tamanho == 0:
            raise HTTPException(400, "O arquivo enviado está vazio.")
        registro = DownloadArquivo(
            titulo=titulo.strip(), descricao=descricao.strip() or None,
            categoria=categoria.strip(), plataforma=plataforma.strip() or None,
            versao=versao.strip() or None, nome_original=nome_original,
            nome_armazenado=nome_armazenado,
            tipo_mime=mimetypes.guess_type(nome_original)[0] or "application/octet-stream",
            tamanho_bytes=tamanho, ativo=True, total_downloads=0,
            criado_por_codigo=usuario["codigo"], criado_por_nome=usuario["nome"],
        )
        db.add(registro)
        await db.commit()
    except Exception:
        destino.unlink(missing_ok=True)
        raise
    finally:
        await arquivo.close()
    return RedirectResponse("/admin/downloads?salvo=1", status_code=303)


@router.post("/admin/downloads/{arquivo_id}/editar")
@limiter.limit("20/minute")
async def editar_download(
    request: Request, arquivo_id: int,
    usuario: dict = Depends(ADMIN), db: AsyncSession = Depends(get_helpdesk_db),
    titulo: str = Form(..., min_length=2, max_length=150),
    descricao: str = Form(""), categoria: str = Form(..., min_length=2, max_length=80),
    plataforma: str = Form(""), versao: str = Form(""),
):
    registro = await db.get(DownloadArquivo, arquivo_id)
    if not registro:
        raise HTTPException(404, "Arquivo não encontrado.")
    registro.titulo = titulo.strip()
    registro.descricao = descricao.strip() or None
    registro.categoria = categoria.strip()
    registro.plataforma = plataforma.strip() or None
    registro.versao = versao.strip() or None
    await db.commit()
    return RedirectResponse("/admin/downloads?atualizado=1", status_code=303)


@router.post("/admin/downloads/{arquivo_id}/toggle")
async def alternar_download(
    arquivo_id: int, usuario: dict = Depends(ADMIN),
    db: AsyncSession = Depends(get_helpdesk_db),
):
    registro = await db.get(DownloadArquivo, arquivo_id)
    if registro:
        registro.ativo = not registro.ativo
        await db.commit()
    return RedirectResponse("/admin/downloads", status_code=303)


@router.post("/admin/downloads/{arquivo_id}/excluir")
async def excluir_download(
    arquivo_id: int, usuario: dict = Depends(ADMIN),
    db: AsyncSession = Depends(get_helpdesk_db),
):
    registro = await db.get(DownloadArquivo, arquivo_id)
    if registro:
        caminho = _diretorio_downloads() / registro.nome_armazenado
        await db.delete(registro)
        await db.commit()
        caminho.unlink(missing_ok=True)
    return RedirectResponse("/admin/downloads?excluido=1", status_code=303)
