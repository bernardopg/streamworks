# Instruções para teste e filtragem de listas M3U IPTV no Linux

## Visão geral
Este documento descreve o processo realizado para baixar, testar e filtrar listas M3U públicas do repositório [iptv-org/iptv](https://github.com/iptv-org/iptv) utilizando apenas ferramentas de linha de comando (bash, curl, VLC) no ambiente Linux do usuário.

## Estrutura de diretórios
```
/home/bitter/iptv/
├── update_list.sh
├── filter_iptv.sh
├── filter_iptv_generic.sh
├── filter_iptv_improved.sh
├── update_all.sh
├── br/
│   ├── br.m3u
│   ├── br_filtered.m3u
│   └── br_filtered_improved.m3u
├── us/
│   ├── us.m3u
│   ├── us_filtered.m3u
│   └── us_filtered_improved.m3u
├── lt/
│   ├── lt.m3u
│   ├── lt_filtered.m3u
│   └── lt_filtered_improved.m3u
├── fr/
│   ├── fr.m3u
│   ├── fr_filtered.m3u
│   └── fr_filtered_improved.m3u
└── de/
    ├── de.m3u
    ├── de_filtered.m3u
    └── de_filtered_improved.m3u
```

## Scripts criados

### 1. `update_list.sh`
Baixa a lista brasileira (`br.m3u`) do repositório iptv-org.
```bash
#!/bin/bash
mkdir -p br
curl -s -L https://raw.githubusercontent.com/iptv-org/iptv/master/streams/br.m3u -o br/br.m3u
echo "Lista brasileira baixada em br/br.m3u"
```

### 2. `filter_iptv.sh` (versão original)
Filtra uma lista M3U verificando se cada URL responde com HEAD (timeout 5s).
```bash
#!/bin/bash
INPUT="$1"
OUTPUT="${INPUT%.m3u}_filtered.m3u"
echo "#EXTM3U" > "$OUTPUT"
grep -v '^#' "$INPUT" | while read -r url; do
    if [[ -z "$url" ]]; then continue; fi
    status=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 --head "$url")
    if [[ "$status" -ge 200 && "$status" -lt 400 ]]; then
        echo "$url" >> "$OUTPUT"
    fi
done
```

### 3. `filter_iptv_generic.sh`
Versão genérica que aceita arquivo de entrada e saída como argumentos.
```bash
#!/bin/bash
INPUT="$1"
OUTPUT="$2"
echo "#EXTM3U" > "$OUTPUT"
grep -v '^#' "$INPUT" | while read -r url; do
    [[ -z "$url" ]] && continue
    status=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 --head "$url")
    if [[ "$status" -ge 200 && "$status" -lt 400 ]]; then
        echo "$url" >> "$OUTPUT"
    fi
done
```

### 4. `update_all.sh`
Baixa listas de vários países (BR, US, LT, FR, DE).
```bash
#!/bin/bash
COUNTRIES=("br" "us" "lt" "fr" "de")
for c in "${COUNTRIES[@]}"; do
    mkdir -p "$c"
    curl -s -L https://raw.githubusercontent.com/iptv-org/iptv/master/streams/${c}.m3u -o "$c/${c}.m3u"
    echo "Lista $c baixada"
done
```

### 5. `filter_iptv_improved.sh`
Versão aprimorada que usa GET com range 0‑0, User‑Agent comum e considera códigos 2xx/3xx como sucesso.
```bash
#!/bin/bash
INPUT="$1"
OUTPUT="${INPUT%.m3u}_filtered_improved.m3u"
echo "#EXTM3U" > "$OUTPUT"
grep -v '^#' "$INPUT" | while read -r url; do
    [[ -z "$url" ]] && continue
    status=$(curl -s -o /dev/null -w "%{http_code}" --max-time 15 \
        --user-agent "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36" \
        --range 0-0 --follow-location "$url")
    if [[ "$status" -ge 200 && "$status" -lt 400 ]]; then
        echo "$url" >> "$OUTPUT"
    fi
done
```

## Execução realizada

1. **Criação do diretório** `/home/bitter/iptv`.
2. **Download inicial** da lista brasileira via `update_list.sh`.
3. **Filtragem inicial** com `filter_iptv.sh` → resultou em apenas `#EXTM3U` (nenhum URL respondeu).
4. **Criação de subpastas** por país e download de listas via `update_all.sh`.
5. **Filtragem genérica** com timeout 5s → ainda nenhum sucesso.
6. **Aumento do timeout** para 15s em `filter_iptv_generic.sh` → nenhum sucesso.
7. **Implementação do script melhorado** `filter_iptv_improved.sh` (GET+range, UA, follow redirects) → executado para cada país; todos os URLs retornaram HTTP 000000 (falha de conexão/timeout).

## Leitura da documentação do repo iptv-org/iptv

- O repositório contém listas M3U organizadas por pasta `streams/` (um arquivo por país/código).
- As listas são atualizadas periodicamente por um bot (`iptv-bot[bot]`).
- O README indica que basta colar o link da playlist em qualquer reprodutor que suporte streaming (ex.: VLC, Kodi, IPTV players).
- Não há autenticação necessária para acesso às listas públicas; porém, alguns streams podem estar geograficamente restritos ou exigir cabeçalhos específicos (Referer, User‑Agent, etc.).
- A seção “How to use?” menciona o uso de VLC Network Panel (imagem no README) como exemplo.

## Situação atual

- Todos os testes de conectividade retornaram **HTTP 000000**, indicando que as conexões não foram estabelecidas ou caíram antes de receber qualquer resposta, mesmo com timeout de 15 s e User‑Agent de navegador.
- Isso sugere que as listas públicas do `iptv-org` estão atualmente indisponíveis ou bloqueadas para o endereço IP deste ambiente (possível bloqueio geográfico, firewall ou requisitos de cabeçalhos adicionais que não estamos fornecendo).
- As listas M3U baixadas estão corretas (contêm os canais e URLs), mas os servidores de stream não estão respondendo às nossas requisições de teste.

## Próximos passos sugeridos

1. **Testar acesso direto** com `curl -v` a algumas URLs para ver os cabeçalhos de resposta e possíveis mensagens de erro.
2. **Experimentar com cabeçalhos adicionais** como `Referer` (alguns streams exigem que a requisição venha de um site específico) ou User‑Agent mais específico (ex.: VLC/3.0.16).
3. **Testar listas de outros países** (ex.: Japão, Coreia) disponíveis no repositório para verificar se o problema é generalizado ou específico a certas regiões.
4. **Caso possua uma lista M3U confiável** (paga ou de fonte conhecida), substituir a lista original e usar o filtro para remover entradas mortas.
5. **Automatizar atualização e filtragem via cron** caso algum stream passe a funcionar no futuro.
6. **Verificar bloqueio em nível de rede** (firewall, proxy) tentando acessar as URLs diretamente do host.

## Como reproduzir

```bash
cd /home/bitter/iptv
# Baixar todas as listas
./update_all.sh
# Filtrar com script melhorado (exemplo para BR)
./filter_iptv_improved.sh br/br.m3u
# Resultado: br/br_filtered_improved.m3u (contém apenas #EXTM3U se nenhum stream responder)
```

## Observação sobre VLC

Para reproduzir uma lista funcional no VLC:
1. Abra o VLC → Mídia → Abrir fluxo de rede.
2. Cole o URL direto de um canal (ex.: um dos `.m3u` lines) ou o link da playlist completa.
3. Clique em “Reproduzir”.

Se a lista contiver URLs funcionais, o VLC irá reproduzir o stream.

---
*Documento gerado em 20/04/2026 com base nas execuções realizadas e na leitura do README do repositório iptv-org/iptv.*