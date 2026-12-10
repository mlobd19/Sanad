"""L'image Docker n'installe que requirements.txt : tout paquet importé par le code (commandes lancées à la
construction de l'image et au démarrage comprises) doit y figurer, sinon le déploiement échoue sur Render.
Bug : compile_translations importait polib, alors réservé à requirements-dev.txt."""
import ast
import re
import sys
from importlib.metadata import packages_distributions
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
FIRST_PARTY = {"apps", "config", "manage"}


def normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def requirements(path: Path) -> set[str]:
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line and not line.startswith("-"):
            names.add(normalize(re.split(r"[\[=<>~! ]", line, maxsplit=1)[0]))
    return names


def imported_modules() -> dict[str, set[str]]:
    """Module de premier niveau importé → fichiers qui l'importent (imports dans les fonctions compris)."""
    found: dict[str, set[str]] = {}
    for root in ("apps", "config"):
        for path in (BACKEND / root).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    found.setdefault(name.split(".")[0], set()).add(str(path.relative_to(BACKEND)))
    return found


def test_every_imported_package_is_in_requirements_txt():
    required = requirements(BACKEND / "requirements.txt")
    distributions = packages_distributions()
    missing = {}
    for module, files in imported_modules().items():
        if module in FIRST_PARTY or module in sys.stdlib_module_names:
            continue
        dists = {normalize(d) for d in distributions.get(module, [])}
        if not dists & required:
            missing[module] = sorted(files)
    assert not missing, f"Paquets importés absents de requirements.txt : {missing}"


def test_docker_image_installs_only_requirements_txt():
    dockerfile = (BACKEND / "Dockerfile").read_text(encoding="utf-8")
    assert "pip install --no-cache-dir -r requirements.txt" in dockerfile
    assert "requirements-dev" not in dockerfile


def test_commands_run_by_the_image_exist():
    """Commandes manage.py lancées à la construction (Dockerfile) et au démarrage (render-start.sh)."""
    from django.core.management import get_commands

    scripts = (BACKEND / "Dockerfile").read_text(encoding="utf-8") + (BACKEND / "render-start.sh").read_text(
        encoding="utf-8")
    commands = set(re.findall(r"manage\.py (\w+)", scripts))
    assert {"compile_translations", "collectstatic", "migrate", "seed_demo"} <= commands
    assert commands <= set(get_commands())


def test_dev_requirements_do_not_duplicate_production_ones():
    dev = requirements(BACKEND / "requirements-dev.txt")
    assert not dev & requirements(BACKEND / "requirements.txt")
