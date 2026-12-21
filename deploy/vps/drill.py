"""Ensayo local de actualización, escalado y recuperación con Docker Compose.

Ejecutar desde la raíz con uv run python -m deploy.vps.drill --help.
Usa únicamente un proyecto efímero, imágenes locales y comprobantes sintéticos.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import httpx
from tests.builders import invoice_pdf, ubl_invoice

ROOT = Path(__file__).resolve().parents[2]
DATABASE = "InvoiceBotDrill"
RESTORED = "InvoiceBotRecovered"
SERVICES = ("api", "worker", "extractor")
# Sin carpetas del host, puertos fijos ni acceso al .env del operador.
OVERRIDE = """
volumes:
  recovered-data:
services:
  sqlserver:
    ports: !reset []
""" + "".join(
    f"  {role}:\n"
    + ('    ports: !override ["127.0.0.1::8000"]\n' if role == "api" else "")
    + """
    environment:
      INVOICEBOT_DB_NAME: ${INVOICEBOT_DB_NAME}
    volumes: !override
      - ${DRILL_VOLUME}:/data
      - sqlserver-backups:/var/opt/mssql/backup
"""
    for role in (*SERVICES, "migrate")
)
ADMIN_CMD = (
    'export INVOICEBOT_DB_USER="${INVOICEBOT_DB_ADMIN_USER:?}" '
    'INVOICEBOT_DB_PASSWORD="${INVOICEBOT_DB_ADMIN_PASSWORD:?}"; exec invoicebot --json "$@"'
)


def require(ok: bool, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


class Drill:
    def __init__(self, directory: Path, image: str):
        self.name = "invoicebot-drill-" + secrets.token_hex(6)
        runtime = directory / "runtime.env"
        runtime.touch(mode=0o600)
        admin = "Db!" + secrets.token_hex(20)
        runtime.write_text(
            f"MSSQL_SA_PASSWORD={admin}\nMSSQL_PID=Developer\n"
            f"INVOICEBOT_DB_ADMIN_USER=sa\nINVOICEBOT_DB_ADMIN_PASSWORD={admin}\n"
            f"INVOICEBOT_DB_PASSWORD=App!{secrets.token_hex(20)}\n"
            f"REDIS_PASSWORD={secrets.token_hex(24)}\n"
            "INVOICEBOT_DB_USER=drill_app\nINVOICEBOT_DB_AUTH=sql\n"
            "INVOICEBOT_DB_TRUST_CERT=true\nINVOICEBOT_DB_SERVER=sqlserver\n"
            "INVOICEBOT_FX_SUNAT=false\nINVOICEBOT_SUNAT_ENABLED=false\n"
            "INVOICEBOT_AI_PROVIDER=mock\nINVOICEBOT_WORKER_THREADS=1\n"
            "INVOICEBOT_API_WORKERS=1\n"
        )
        override = directory / "drill.yaml"
        override.write_text(OVERRIDE)
        self.env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "HOME", "USER", "XDG_RUNTIME_DIR", "DOCKER_CONFIG"}
        }
        self.env.update(
            INVOICEBOT_IMAGE=image,
            INVOICEBOT_COMPOSE_ENV=str(runtime),
            INVOICEBOT_DB_NAME=DATABASE,
            DRILL_VOLUME="invoicebot-data",
        )
        self.command = [
            "docker",
            "compose",
            "-p",
            self.name,
            "--env-file",
            str(runtime),
            "-f",
            str(ROOT / "docker-compose.yml"),
            "-f",
            str(override),
            "--profile",
            "sql",
        ]
        self.documents: dict[str, bytes] = {}
        self.key = ""

    def compose(self, *args: str, data: bytes = b"") -> bytes:
        proc = subprocess.run(  # noqa: S603
            [*self.command, *args],
            env=self.env,
            check=False,
            input=data,
            capture_output=True,
            cwd=ROOT,
            timeout=240,
        )
        if proc.returncode:
            # No mostrar stdout: contiene credenciales en apikey create y archivos en tar.
            raise RuntimeError(f"Compose {args[0]}: {proc.stderr.decode(errors='replace')[-900:]}")
        return proc.stdout

    def cli(self, *args: str, admin: bool = False) -> dict:
        cmd = ("run", "--rm", "--no-deps", "--pull", "never", "-T")
        if admin:
            output = self.compose(
                *cmd, "--entrypoint", "sh", "migrate", "-ec", ADMIN_CMD, "sh", *args
            )
        else:
            output = self.compose(*cmd, "migrate", "--json", *args)
        return json.loads(output)

    @contextmanager
    def start(self, replicas: int) -> Iterator[httpx.Client]:
        self.compose(
            "up",
            "-d",
            "--wait",
            "--wait-timeout",
            "120",
            "--no-build",
            "--pull",
            "never",
            "--scale",
            f"worker={replicas}",
            "--scale",
            f"extractor={replicas}",
            *SERVICES,
        )
        for role in ("worker", "extractor"):
            ids = self.compose("ps", "--status", "running", "-q", role).splitlines()
            require(len(ids) == replicas, f"Número de réplicas incorrecto para {role}")
        url = "http://" + self.compose("port", "api", "8000").decode().strip()
        with httpx.Client(
            base_url=url, headers={"X-API-Key": self.key}, timeout=30, trust_env=False
        ) as client:
            client.get("/readyz").raise_for_status()
            yield client

    def batch(self, client: httpx.Client, count: int, replicas: int) -> None:
        # El worker lee el XML directamente. El PDF sin XML asociado pasa al extractor.
        start = len(self.documents) // 2 + 1
        batch = {
            n: {
                f"xml-{n}.xml": ubl_invoice(doc_id=f"F001-{n:08d}"),
                f"pdf-{n}.pdf": invoice_pdf(
                    series="F002", number=f"{n:08d}", taxable="100.00", igv="18.00", total="118.00"
                ),
            }
            for n in range(start, start + count)
        }
        for files in batch.values():
            self.documents.update(files)

        def upload(n: int) -> int:
            response = client.post(
                "/api/v1/documents",
                files=[("files", (name, data)) for name, data in batch[n].items()],
                headers={"Idempotency-Key": f"drill-upload-{n}"},
            )
            return response.raise_for_status().json()["job"]["id"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = set(pool.map(upload, batch))
        require(len(ids) == count and upload(start) in ids, "Falló la idempotencia")
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            jobs = client.get("/api/v1/jobs?limit=200").raise_for_status().json()["items"]
            require(not any(j["status"] == "failed" for j in jobs), "Hay trabajos fallidos")
            if (
                jobs
                and all(j["status"] == "succeeded" for j in jobs)
                and client.get("/api/v1/invoices").raise_for_status().json()["total"]
                == len(self.documents)
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("El lote no se completó en 120 segundos")
        for task in ("documents.scan", "documents.process"):
            hosts = {
                j["worker"].split(":")[0]
                for j in jobs
                if j["task"] == task and (j["id"] in ids or j["parent_id"] in ids)
            }
            require(
                len(hosts) == replicas,
                f"{task}: solo trabajaron {len(hosts)} de {replicas} réplicas",
            )
        print(
            f"Lote de {count * 2} comprobantes, réplicas por cola activas {replicas}",
            flush=True,
        )

    def verify(self, client: httpx.Client) -> None:
        result = client.get("/api/v1/invoices").raise_for_status().json()
        names = {row["file_name"] for row in result["items"]}
        require(
            result["total"] == len(self.documents) and names == self.documents.keys(),
            "Faltan facturas o hay duplicados",
        )
        for row in result["items"]:
            document = client.get(
                f"/api/v1/invoices/{row['invoice_id']}/document"
            ).raise_for_status()
            require(
                row["total_cents"] == 11800
                and document.content == self.documents[row["file_name"]],
                "Datos o archivo recuperado distintos del original",
            )

    def recover(self) -> None:
        self.compose("stop", *SERVICES)
        backup = self.cli("backup", admin=True)["path"]
        require(
            bool(re.fullmatch(r"/var/opt/mssql/backup/InvoiceBotDrill-\d{8}-\d{6}\.bak", backup)),
            "Ruta de copia inesperada",
        )
        tar = (
            "run",
            "--rm",
            "--no-deps",
            "--pull",
            "never",
            "-T",
            "--entrypoint",
            "tar",
            "migrate",
            "-C",
            "/data",
        )
        snapshot = self.compose(*tar, "-cf", "-", ".")
        start = time.monotonic()
        # Impide que una réplica aún configurada con la base original dé un falso positivo.
        sql = f"""ALTER DATABASE [{DATABASE}] SET OFFLINE WITH ROLLBACK IMMEDIATE;
            RESTORE DATABASE [{RESTORED}] FROM DISK = N'{backup}' WITH CHECKSUM,
            MOVE N'{DATABASE}' TO N'/var/opt/mssql/data/{RESTORED}.mdf',
            MOVE N'{DATABASE}_log' TO N'/var/opt/mssql/data/{RESTORED}_log.ldf';
            DBCC CHECKDB ([{RESTORED}]) WITH NO_INFOMSGS;"""
        self.compose(
            "exec",
            "-T",
            "sqlserver",
            "sh",
            "-ec",
            'export SQLCMDPASSWORD="$MSSQL_SA_PASSWORD"; exec /opt/mssql-tools18/bin/sqlcmd -S localhost -U sa -C -b -Q "$1"',
            "sh",
            sql,
        )
        self.env.update(INVOICEBOT_DB_NAME=RESTORED, DRILL_VOLUME="recovered-data")
        self.compose(*tar, "-xf", "-", data=snapshot)
        with self.start(1) as client:
            self.verify(client)
            print(
                f"Restauración verificada en {time.monotonic() - start:.1f} s con {len(self.documents)} originales",
                flush=True,
            )
            self.batch(client, 1, 1)
            self.verify(client)

    def run(self, candidate: str) -> None:
        print(f"Proyecto temporal {self.name}", flush=True)
        for image in (self.env["INVOICEBOT_IMAGE"], candidate):
            subprocess.run(  # noqa: S603
                ["docker", "image", "inspect", "--format", "{{.Id}}", "--", image],  # noqa: S607
                env=self.env,
                check=True,
                timeout=30,
            )
        self.compose(
            "up", "-d", "--wait", "--wait-timeout", "120", "--pull", "never", "sqlserver", "redis"
        )
        self.compose(
            "exec", "-T", "-u", "root", "sqlserver", "chown", "mssql:mssql", "/var/opt/mssql/backup"
        )
        print("SQL Server y Redis disponibles", flush=True)
        self.cli("db", "init")
        previous = self.cli("db", "status")["current"]
        self.key = self.cli("apikey", "create", "drill")["key"]
        with self.start(1) as client:
            self.batch(client, 1, 1)
            self.verify(client)
        self.compose("stop", *SERVICES)
        print(f"Actualizando a {candidate}", flush=True)
        self.env["INVOICEBOT_IMAGE"] = candidate
        migration = self.cli("db", "migrate", admin=True)
        require(
            not migration["applied"] or bool(migration["backup"]),
            "Falta copia previa a la migración",
        )
        status = self.cli("db", "status")
        require(not status["pending"] and not status["ahead"], "Esquema incompatible")
        require(not self.cli("db", "migrate")["applied"], "La migración no es idempotente")
        print(
            f"Esquema v{previous} → v{status['current']}. Migraciones {migration['applied']}",
            flush=True,
        )
        with self.start(2) as client:
            self.verify(client)
            self.batch(client, 16, 2)
            self.verify(client)
        print("Comprobando la recuperación de SQL y /data", flush=True)
        self.recover()
        print("Ensayo completado. La instalación recuperada admite nuevos documentos.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", required=True, help="Imagen local de partida")
    parser.add_argument("--candidate", required=True, help="Imagen local candidata")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="invoicebot-drill-") as tmp:
        drill = Drill(Path(tmp), args.previous)
        try:
            drill.run(args.candidate)
        finally:
            drill.compose("down", "--volumes", "--timeout", "12")


if __name__ == "__main__":
    main()
