"""
Reading LCM's data-storer (backend) by reflection, for the read worker.

Worker-process only, like `worker_real_backend.py`: every .NET touch is lazy
and sits behind a small function so the mock tests can replace it. Nothing
here imports pythonnet at module load, so the server process can import the
module (the tests do) without FieldWorks.

`IDataStorer` is internal to SIL.LCModel, so it is looked up by NAME through
the cache's own assembly rather than imported. The type name says whether the
project is open through the shared backend (project sharing ON):
`SharedXMLBackendProvider`; any other name is a plain, locked backend.
"""

from __future__ import annotations

from typing import Any, Optional

#: `type(IDataStorer).Name` when the project is shared (project sharing ON).
SHARED_STORER_NAME = "SharedXMLBackendProvider"


def _get_storer(cache: Any) -> Any:
    """The cache's `IDataStorer` service object, or None if it is not found."""
    itype = cache.GetType().Assembly.GetType("SIL.LCModel.Infrastructure.IDataStorer")
    if itype is None:
        return None
    return cache.ServiceLocator.GetService(itype)


def storer_type_name(cache: Any) -> Optional[str]:
    """The backend's class name, or None when it cannot be read.

    None means "unknown", never "plain": a caller must not treat an unreadable
    backend as one of the two known kinds.
    """
    try:
        storer = _get_storer(cache)
        if storer is None:
            return None
        name = str(storer.GetType().Name)
        return name or None
    except Exception:  # noqa: BLE001 -- unknown, never a guess
        return None
