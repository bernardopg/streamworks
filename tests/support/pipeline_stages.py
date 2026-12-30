"""O ``streamworks`` da raiz de teste.

O ``run_pipeline_remote.sh`` de verdade chama ``streamworks cli daily …``: aqui
saem o Discovery, os logos e a publicação, e cada etapa restante é a função real
do pipeline. O resto dos comandos vai para o CLI de sempre.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

if sys.argv[1:3] == ["cli", "daily"]:
    import iptv_pipeline as pipeline

    with pipeline.pipeline_run():
        pipeline.fetch_sources(timeout=5, workers=4)
        pipeline.merge_playlists()
        pipeline.normalize_playlist(scope="linear")
        pipeline.validate_playlist(timeout=5, workers=4)
        pipeline.render_dashboard(pipeline.build_stats())
else:
    from streamworks_hub import main

    raise SystemExit(main())
