"""Loads and provides access to MaMMoS ontology which is part of EMMO.

Loads and provides access to the MaMMoS magnetic materials ontology, including
everything from the EMMO ontology, via the `EMMOntoPy` library. The ontology is loaded
from ``.ttl`` (Turtle) files distributed with mammos-entity. Parsing them is slow, so
the parsed quadstore is cached in the user cache directory and reused on later imports.
"""

import hashlib
import importlib.metadata
import os
import sqlite3
from contextlib import closing
from logging import getLogger
from pathlib import Path

import filelock
import ontopy
import owlready2
import platformdirs

logger = getLogger(__name__)

_MAGMO_TTL = (Path(__file__).parent / "ontology" / "magmo-inferred.ttl").resolve()


def _parse_ttl(world: ontopy.World) -> ontopy.ontology.Ontology:
    """Parse the bundled ontology into ``world``."""
    # using pathlib.Path(...).as_uri() causes ontopy to fail on Windows, therefore
    # we construct the file uri manually in the form required for ontopy
    magmo_ttl = f"file://{_MAGMO_TTL!s}"
    logger.debug("loading magmo from '%s'", magmo_ttl)
    # no internet access is required to resolve the inferred ontology
    return world.get_ontology(magmo_ttl).load()


def _cache_file() -> Path:
    """Return the cache path for the bundled ontology and the installed parsers."""
    key = hashlib.sha256(_MAGMO_TTL.read_bytes())
    for package in ("owlready2", "emmontopy"):
        key.update(importlib.metadata.version(package).encode())
    cache_dir = Path(platformdirs.user_cache_dir("mammos-entity", appauthor=False))
    return cache_dir / f"magmo-{key.hexdigest()[:16]}.sqlite3"


def _build_cache(cache_file: Path) -> None:
    """Parse the ontology and save its quadstore to ``cache_file``."""
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    with filelock.FileLock(f"{cache_file}.lock"):
        if cache_file.exists():  # built by another process while we waited
            return
        logger.debug("building ontology cache '%s'", cache_file)
        tmp = cache_file.with_suffix(f".{os.getpid()}.tmp")
        try:
            world = ontopy.World(filename=str(tmp))
            _parse_ttl(world)
            world.save()
            world.close()
            os.replace(tmp, cache_file)
        finally:
            tmp.unlink(missing_ok=True)


def _load_cache(cache_file: Path) -> ontopy.ontology.Ontology:
    """Load the ontology from ``cache_file`` into an in-memory world."""
    # Copy into memory so the shared cache file is never written to, and the ontology
    # stays modifiable per process as it would be after parsing the ttl file.
    memory = sqlite3.connect(":memory:", check_same_thread=False)
    with closing(sqlite3.connect(f"{cache_file.as_uri()}?mode=ro", uri=True)) as disk:
        disk.backup(memory)
    # owlready2 only skips creating new tables if ``filename`` names an existing file.
    world = ontopy.World(filename=str(cache_file), connection=memory)
    (magmo,) = (onto for iri, onto in world.ontologies.items() if iri != "http://anonymous/")
    # Python-side state that ontopy's Ontology.load() sets and the quadstore lacks.
    magmo.name = magmo.prefix = _MAGMO_TTL.stem
    top = world["http://www.w3.org/2002/07/owl#topObjectProperty"]
    magmo._special_labels = {
        "Thing": owlready2.Thing,
        "Nothing": owlready2.Nothing,
        "topObjectProperty": top,
        "owl:Thing": owlready2.Thing,
        "owl:Nothing": owlready2.Nothing,
        "owl:topObjectProperty": top,
    }
    return magmo


def load_offline_ontology() -> ontopy.ontology.Ontology:
    """Load EMMO and MaMMoS ontology from 'ontology' directory.

    The returned ontology object contains all definitions from both ontologies, EMMO is
    in the attribute ``.imported_ontologies`` and accessible in other methods when using
    ``imported=True``.

    The parsed ontology is cached in the user cache directory. If the cache cannot be
    written or read, the ontology is parsed from the ``.ttl`` file instead.

    """
    try:
        cache_file = _cache_file()
        if not cache_file.exists():
            _build_cache(cache_file)
        return _load_cache(cache_file)
    except (OSError, sqlite3.Error) as exc:
        logger.warning("ontology cache unavailable, parsing ontology instead: %s", exc)
        return _parse_ttl(ontopy.World())


def load_online_ontology() -> ontopy.ontology.Ontology:
    """Fetch EMMO and MaMMoS ontology from the internet."""
    # We need to only load the MaMMoS ontology explicitly. Ontopy will automatically
    # fetch EMMO as dependency of the MaMMoS ontology.
    return ontopy.ontology.get_ontology(
        "https://raw.githubusercontent.com/MaMMoS-project/MagneticMaterialsOntology/refs/heads/main/magnetic_material_mammos.ttl"
    ).load()


mammos_ontology = load_offline_ontology()


def search_labels(text: str, auto_wildcard: bool = True) -> list[str]:
    """Search entity labels by name.

    The string ``text`` is searched into ``label``, ``prefLabel``, and ``altLabel`` of
    all entities. The match is case sensitive. The returned label is always the
    ``prefLabel``.

    This function uses internally the method ``.search()`` of
    ``mammos_entity.mammos_ontology``.

    Args:
        text: String to match.
        auto_wildcard: If True, the wildcard ``*`` is added at the beginning
            and at the end of the string ``text``. This allows partial matches, finding
            labels containing ``text``. If False, only labels identical to ``text``
            are returned.

            Passing ``"text", auto_wildcard=True`` is identical to passing
            ``"*text*", auto_wildcard=False``.

    Examples:
        >>> import mammos_entity as me
        >>> me.search_labels("ShapeAnisotropy")
        ['ShapeAnisotropy', 'ShapeAnisotropyConstant']

        >>> me.search_labels("Magnetization")
        ['MagneticMomentPerUnitMass', 'Magnetization', 'MassMagnetizationUnit', 'Remanence', 'SaturationMagnetization', 'SpontaneousMagnetization']

        ``'MagneticMomentPerUnitMass'`` appears because ``'MassMagnetization'`` is
        in its ``altLabel``.

        >>> me.search_labels("Magnetization", auto_wildcard=False)
        ['Magnetization']

    """  # noqa:E501
    label = f"*{text}*" if auto_wildcard else text
    match_by_label = set(mammos_ontology.search(label=label))
    match_by_prefLabel = set(mammos_ontology.search(prefLabel=label))
    match_by_altLabel = set(mammos_ontology.search(altLabel=label))
    possible_things = match_by_label | match_by_prefLabel | match_by_altLabel
    return sorted(
        str(thing.get_preferred_label()) for thing in possible_things if hasattr(thing, "get_preferred_label")
    )
