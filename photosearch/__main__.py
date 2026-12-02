"""`python -m photosearch [serve | check | fetch repo@rev ... | selftest]`, run from the repository folder by the
photo-search environment's Python (scripts/stacklib/photos.py builds the command)."""
from __future__ import annotations

import json
import sys


def check() -> int:
    """Import every compiled dependency (Smart App Control refuses DLLs one by one) and report versions as JSON."""
    out = {}
    import numpy
    import PIL
    import psutil
    import safetensors
    import tokenizers
    import torch
    import transformers

    out.update(numpy=numpy.__version__, pillow=PIL.__version__, psutil=psutil.__version__, torch=torch.__version__,
               transformers=transformers.__version__, tokenizers=tokenizers.__version__, safetensors=safetensors.__version__,
               cuda=torch.cuda.is_available())
    import cv2

    cv2.SIFT_create()
    out["opencv"] = cv2.__version__
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
        out["pillow_heif"] = pillow_heif.__version__
    except Exception as e:  # noqa: BLE001 - optional: HEIC photos are then counted as unsupported
        out["pillow_heif"] = f"unavailable ({type(e).__name__}: {e})"
    print(json.dumps(out))
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else "serve"
    if cmd == "serve":
        from .config import Settings
        from .service import serve

        serve(Settings.from_env())
        return 0
    if cmd == "check":
        return check()
    if cmd == "fetch":
        from .fetch import main as fetch_main

        return fetch_main(argv[1:])
    if cmd == "selftest":
        from .selftest import main as selftest_main

        return selftest_main(argv[1:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
