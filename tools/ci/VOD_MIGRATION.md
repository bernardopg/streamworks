# Migração de mídia declarada e verificação do catálogo

1. Preserve os ponteiros linear e VOD, a configuração e os hashes anteriores.
   Trabalhe em cópia isolada. Não mude o limite de queda.
2. Classifique a lista completa por tipo, país, UF, canal, série e episódio.
   Compare a execução padrão com IPTV_TVG_TYPE_VOD=1 em ambiente isolado.
   Separe filmes marcados como séries e divergências de edição para revisão.
3. Confira HLS por conteúdo, inclusive variantes e faixas de áudio. Teste
   início, avanço, troca de idioma e retomada pelo proxy. Um manifesto
   acessível ou o código zero do FFmpeg sozinho não comprova reprodução.
   Não libere protocolos ou extensões globalmente.
4. Importe no catálogo semanal em ambiente de ensaio e confira duplicatas.
   Publique primeiro o VOD pelo fluxo protegido. Mantenha o linear intacto.
5. Confira o hash do SQLite servido e o identificador do ponteiro VOD.
   Use o banco de destino em modo de leitura e um arquivo de saída novo.

   ```sh
   PYTHONPATH=src python tools/ci/vod_migration_audit.py \
     --playlist "$LINEAR" --destination "$VOD_DB" \
     --run-id "$VOD_RUN" --output "$REPORT"
   ```

6. A ferramenta retorna 0 para identidades confirmadas, 3 para retenção e
   2 para erro. O resultado mede correspondência dos registros. Não altera
   a proteção de publicação nem autoriza automaticamente a remoção linear.
7. Com `IPTV_TVG_TYPE_VOD=1` no `.env` do cálculo, o daily manda os
   declarados ao `vod-merged.m3u`, e o job semanal os importa. Enquanto o
   linear publicado ainda os tiver, a trava desconta apenas os que o VOD
   apontado por `vod-current.json` já serve (hash conferido, mesmo endereço e
   título). A mensagem do run segurado mostra quantos passaram e quantas
   perdas restam. As perdas de canal continuam segurando a publicação.
8. Compare o conjunto funcional, as edições estaduais e os favoritos. Se
   houver perdas sem explicação ou mudança de ponteiro, mantenha a versão
   anterior e refaça a prova. Após a publicação confira o índice servido,
   o hash do VOD e os controles de reprodução nos clientes.
