"""Safe project discovery and editor opening adapter."""

import os
from pathlib import Path
import shutil
import subprocess


class ProjectService:
    def __init__(self, root_loader, editor_launcher=None):
        self.root_loader = root_loader
        self.editor_launcher = editor_launcher or self._launch_editor

    def search(self, query: str) -> list[Path]:
        root = Path(self.root_loader()).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError("A pasta de projetos configurada não está disponível.")
        matches = []
        for candidate in root.rglob("*"):
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, ValueError):
                continue
            if resolved.is_dir() and candidate.name.casefold() == query.casefold():
                matches.append(resolved)
        return sorted(set(matches), key=lambda path: str(path).casefold())

    def validate_target(self, requested: str) -> Path:
        root = Path(self.root_loader()).expanduser().resolve(strict=True)
        candidate = Path(requested).expanduser().resolve(strict=True)
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ValueError("O projeto está fora da pasta configurada.") from exc
        if not candidate.is_dir():
            raise ValueError("O projeto selecionado não existe ou não é uma pasta.")
        return candidate

    def matches(self, query: str) -> list[Path]:
        """Return exact name matches, accepting a canonical path to disambiguate."""
        try:
            selected = self.validate_target(query)
        except (OSError, ValueError):
            try:
                selected = self.validate_target(str(Path(query).resolve(strict=True)))
            except (OSError, ValueError):
                selected = None
        if selected is not None:
            return [selected]
        matches = self.search(query)
        return matches

    def open(self, project_path: str) -> dict[str, str]:
        project = self.validate_target(project_path)
        editor = self.find_editor()
        if editor is None:
            raise FileNotFoundError("VS Code ou Antigravity não foi encontrado neste computador.")
        self.editor_launcher(editor, project)
        return {"editor": Path(editor).stem, "project_path": str(project)}

    @staticmethod
    def find_editor() -> str | None:
        if os.name == "nt":
            for root in (os.getenv("LOCALAPPDATA", ""), os.getenv("ProgramFiles", "")):
                if root:
                    for relative in (
                        r"Programs\Microsoft VS Code\Code.exe",
                        r"Programs\Antigravity\Antigravity.exe",
                        r"Antigravity\Antigravity.exe",
                    ):
                        path = Path(root) / relative
                        if path.is_file():
                            return str(path)
        for name in ("code", "antigravity", "code.cmd"):
            found = shutil.which(name)
            if found:
                return found
        return None

    @staticmethod
    def _launch_editor(editor: str, project: Path) -> None:
        if os.name == "nt" and Path(editor).suffix.casefold() in {".cmd", ".bat"}:
            subprocess.Popen(["cmd.exe", "/d", "/c", editor, str(project)], close_fds=True)
            return
        subprocess.Popen([editor, str(project)], close_fds=True)


class ProjectActionExecutor:
    def __init__(self, service: ProjectService, fallback=None):
        self.service = service
        self.fallback = fallback

    def execute(self, tool: str, target):
        if tool == "projects.open_project":
            return self.service.open(target["project_path"])
        if self.fallback is not None:
            return self.fallback.execute(tool, target)
        return {"message": "Ação autorizada; executor não configurado."}
