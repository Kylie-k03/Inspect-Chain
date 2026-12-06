"""Quality history: importer, stats, control charts. Owner: P3. Provides history.import_bundle().

import_bundle lives in importer.py: no submodule is named import_bundle, so nothing can replace
the function on this package.
"""

from .importer import import_bundle

__all__ = ["import_bundle"]
