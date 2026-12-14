"""Keep the SciPy stats helper as source for Python 3.12.0 frozen builds.

Python 3.12.0's bytecode handling can rewrite this module's comprehensions
incorrectly when bundled as bytecode. Collecting only this module as source
preserves the interpreter's normal compilation while leaving the rest of SciPy
in PyInstaller's default collection mode.
"""

module_collection_mode = "py"
