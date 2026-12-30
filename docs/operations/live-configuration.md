# Configuração ao vivo

Ajustes, listas e credenciais mudam pela tela **Configurações** do Hub e valem
sem `docker compose up`. Esta página mostra onde cada coisa fica, qual valor
vence e como conferir quem mudou o quê. O formato de cada arquivo está no
[guia de configuração](../reference/configuration.md).

## O que cada aba altera

| Aba | Grava em | Quando vale |
| --- | --- | --- |
| Ajustes e Pipeline | `config/runtime_settings.json` | o momento aparece em cada campo: imediato, próximo run ou reinício |
| Segredos (dentro de Ajustes) | `data/runtime_secrets.json` | conforme a credencial |
| Fontes, lista de todo run | `config/sources.txt` | próximo run |
| Fontes, lista semanal do Cinema | `config/sources-vod.txt` | próxima coleta semanal |
| Filtros | `config/filters.txt` | próximo run |
| Hosts bloqueados | `config/blocked_hosts.txt` | próximo run |
| Aliases de logo | `config/logo_aliases.txt` | próxima coleta de logos |
| EPGs | `config/epgs.txt` | próxima atualização do guia |
| Descoberta | `config/discovery_seeds.txt` | próxima descoberta |
| Aparelhos | registro de tokens do servidor | na hora |
| Player e Desktop | preferências do próprio navegador ou aplicativo | na próxima reprodução ou na hora |

Um job em curso mantém os valores com que começou.

## Qual valor vence

Para as chaves de Ajustes, da mais forte para a mais fraca:

1. o valor salvo pela interface;
2. o ambiente do contêiner: `environment:` do compose, inclusive o arquivo de
   override, e depois o `.env`;
3. o padrão do código.

Cada campo mostra de onde vem o valor herdado. **Restaurar** apaga o valor da
interface e volta ao herdado. Antes de salvar, a tela lista cada alteração com
o valor atual e o novo.

Capacidade da máquina (memória, processadores) continua no override do compose;
veja [Precedência da configuração nos jobs](docker-local.md).

## Alterar uma lista

1. Abra a aba e use **Adicionar**, ou clique num item para editar.
2. Confira a mensagem de confirmação. **Desfazer** reverte a última operação.
3. Se aparecer "revisão desatualizada, recarregue a lista", outra pessoa ou
   uma automação mudou o arquivo depois que a tela foi aberta. Recarregue e
   refaça a alteração; nada foi gravado.

Endereço com credencial aparece com `***`. Deixe-o como está para manter a
credencial ou escreva-o completo para trocar.

A interface reescreve só a linha do item, preserva comentários e guarda a
versão anterior num arquivo `.bak`. Restaurar um item apagado o devolve no fim
da lista; nos EPGs e nos aliases a ordem é a prioridade, então prefira
**Desligar** a apagar.

Quando o servidor que publica não é o que executa o pipeline, a mudança viaja
até a máquina dos jobs e vale no primeiro job depois de chegar. O topo da tela
mostra quantas estão a caminho e as que foram recusadas, com o motivo. O
caminho está em [Stack Docker](docker-local.md#precedência-da-configuração-nos-jobs).

## Segredos

A interface mostra apenas se a credencial está definida e de onde ela vem.
O valor nunca volta para a tela nem para o histórico. **Revogar** remove a
substituição local; se o ambiente ainda define a chave, ela volta a valer.
O arquivo guarda os valores em claro com modo `0600`: proteja também as cópias
de segurança.

## Histórico

A aba **Histórico** mostra as últimas 100 alterações de cada tipo, com autor,
data e os valores de antes e depois. Endereços aparecem mascarados, porque uma
URL de fonte pode conter credencial, e segredos aparecem só como "Definido" ou
"Ausente". O registro completo fica em `data/config_audit.jsonl`.

## Conferir que valeu

1. Salve um ajuste marcado como "No próximo run" e anote a versão que a tela
   mostra.
2. Dispare um run ou espere o agendado.
3. A tela passa a mostrar a versão usada na última exportação para um job.
   Versões iguais indicam que o job recebeu a alteração.

O teste `apps/hub/e2e/realBackend.spec.ts` repete esse caminho contra o servidor
real: altera um ajuste e um item de cada lista pela interface, confere o arquivo
gravado, desfaz e lê o histórico.
