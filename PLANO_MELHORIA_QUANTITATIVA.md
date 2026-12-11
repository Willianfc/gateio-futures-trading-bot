# Plano de Melhoria Quantitativa

## 1. Resumo executivo

**A estratégia atual não demonstrou edge estatisticamente confiável nos dados analisados.** No recorte identificado como live pelo momento em que a execução real foi ativada, o *livro local* registrou 108 fechamentos, PnL líquido **−US$7,9106**, Profit Factor (PF) **0,648**, expectativa **−US$0,07325/trade**, drawdown realizado máximo **US$12,3605** e 20,37% de vitórias. Não confundir esse resultado contábil com extrato auditado da Gate: faltam fills/taxas de saída e reconciliação da exchange. O recorte são ~42 horas de operações fechadas; não prova ausência de edge em todos os regimes futuros. A amostra disponível é insuficiente para afirmar que existe ou não edge estatístico duradouro.

**ALERTA OPERACIONAL P0:** no momento da consulta, 1.347 `close_exception` já estavam gravados (e o número continuou aumentando em leituras subsequentes, chegando a 1.385 às 08/10 12:01 UTC), com erros Gate `INCREASE_POSITION/empty position` e redução maior que a posição real. O banco mantém 4 posições abertas não excluídas, algumas antigas, enquanto o último fechamento persistido ocorreu em 08/10 às 10:26 UTC e os erros continuaram depois. Isso **não** prova se existe exposição real agora; prova que o estado local pode estar divergente. Confirmar manualmente na Gate as posições, ordens condicionais e saldo; não é seguro inferir proteção de stops pelo dashboard. Nenhuma ordem nem chamada à Gate foi feita nesta auditoria.

Prioridade: verificar reconciliação/proteção e contabilidade antes de otimizar sinais. Paper +US$49,82 não é evidência de rentabilidade live: tem tamanho de margem e lógica de saída historicamente diferentes, e não identifica o modo por registro.

## 2. Período e qualidade dos dados

Leitura por SQLite **somente leitura**, com backup transacional em memória para as análises reproduzíveis de `analysis/analyze_performance.py`. Banco `data/trading.db`: candles 1m 172.992 (02/10/2026 15:04 até 08/10 10:26 UTC), 41 símbolos; snapshots de mercado 1.342.765 (02/10 18:25 até 08/10 10:26 UTC); 366 sinais, 366 ordens e 366 fills **de entrada** (05/10 13:46 até 08/10 10:26 UTC); 371 posições, 365 fechadas, 6 marcadas abertas (2 dessas excluídas), 231 ciclos (nenhum `ended_at` preenchido no instantâneo); 2.109 eventos no primeiro inventário (eventos continuaram sendo escritos). Posições de 14 ativos; 12 ativos com fechamentos no recorte live. Histórico fechado: 05/10 13:46 a 08/10 10:26 UTC. Live identificado pelos IDs **≥258**, início 06/10 16:59 UTC; IDs ≤257 = 257 fechamentos paper. Este corte é inferido do histórico da ativação e dos IDs, **não** de um campo de modo: validar com extrato antes de usar como verdade contábil. Dos 108 fechamentos live, IDs 261 e 266 são recuperações de posição sem sinal/fill novo (contabilidade com taxa de entrada não recuperada); subamostra diretamente associada a sinais: 106.

### QUALIDADE DOS DADOS

| Severidade | Evidência | Consequência |
|---|---|---|
| OK | 0 chaves de candle duplicadas (`UNIQUE(contract,interval,timestamp)`); 0 OHLC/volume inválidos pela checagem básica | Não garante completude intraminuto. |
| OK | 366 sinais têm 366 ordens vinculadas; fills ligam a `orders.external_id`, **não** a `orders.id`; 0 preços de entrada divergentes entre 366 posições com fill próximo e fill local | Fill local é gerado pela mesma resposta da ordem, não confirmação independente. |
| ATENÇÃO | 3.860 intervalos >1 minuto entre candles persistidos por símbolo (máximo 5.255 minutos); cobertura mediana de **21,1%** dos minutos de vida nas 102 trades live com algum candle | Persistência amostra candles recentes principalmente quando bot está sem posições; não equivale necessariamente a falha WS, mas inviabiliza reconstrução fiel de MFE, MAE, stops ou modelo fechado. |
| ATENÇÃO | 2 fechamentos recuperados sem sinal e 5 posições do livro sem fill de abertura próximo; 6 abertas no livro, 2 excluídas, outras antigas | Recuperação insere nova linha em vez de vincular à existente; `excluded=1` não remove status `open`. |
| ATENÇÃO | Todos os 366 sinais estão `pending` apesar de ordens `filled`; 231 ciclos sem `ended_at` | Não usar `signals.status` nem ciclos como ground truth de sucesso. |
| ERRO | Nenhum fill de **saída** armazenado; `orders` só documenta aberturas; 18 `open_exception` por saldo insuficiente, espelhadas por 18 `open_failed` | Fee/exit/slippage live não verificáveis independentemente; sinal de margem/execução divergente. |
| CRÍTICO | ≥1.347 falhas repetidas de close (`empty position`, `position size -107 while reduce order -129`), estado local não reconciliado | Bot pode tentar fechar uma posição inexistente ou tamanho incorreto; dashboard/limites de risco não confiáveis. |
| ATENÇÃO | Banco grava `opened_at`/`closed_at` ambos REAL epoch (365 fechadas + 6 abertas); broker em memória usa ISO; recovery redefine tempo de abertura | Suspeita de formato inconsistente *dentro da tabela* foi descartada, mas duração após restart pode ser falsa. |
| ATENÇÃO | 2 eventos `loop_error`; código/log registram requisições HTTP inclusive URL de Telegram em logs | Verificar acesso/retensão de logs: URL contém token e não deve ser divulgada. |

`bot_events` é a tabela correta; não há tabela `events`. Logs: `logs/bot.log`, console redirecionado em `logs_live.txt`; `bot.log` também existe na raiz. Não reproduzir tokens dos logs. Nenhum evento de ordem rejeitada pode ser confundido com trade negativo; ordens não preenchidas não entram no PF.

## 3. Baseline atual

**BASELINE_ATUAL = recorte de livro local live IDs ≥258, fechado, `excluded=0`, 108 operações, inclusive 2 recuperadas; preços/taxas estimadas conforme gravados; sem funding efetivo.** PnL −7,9106; PF 0,648; expectativa −0,07325; DD realizado 12,3605 (61,8% de US$20 iniciais, não drawdown da equity da Gate); win rate 20,37%; payoff 2,533; fees 9,9590; 85 stops (78,7%); score em 106 trades vinculados: 44 em 55–59, 28 em 60–64, 19 em 65–69, 7 em 70–74, 8 em 75–79; zero ≥80. Controle de sensibilidade sem recuperadas: **106 trades, −US$9,7525, PF 0,566, expectativa −US$0,09200**. Nunca mesclar esse baseline ao paper 257 trades, +49,8182, PF 1,551; dados de saída paper incluem 112 `take_profit_1` versus nenhum live (estratégia mudou). Fonte: `positions`, `signals` + análise reproduzível.

## 4. Performance global

| Métrica | Live livro local | Paper histórico, **não comparável** |
|---|---:|---:|
| Trades / winners / losers / zero | 108 / 22 / 86 / 0 | 257 / 106 / 151 / 0 |
| Win / loss rate | 20,37% / 79,63% | 41,25% / 58,75% |
| Soma de trades líquidos positivos / negativos | +14,5547 / −22,4653 | +140,3090 / −90,4908 |
| Líquido / PF / expectativa | −7,9106 / 0,648 / −0,07325 | +49,8182 / 1,551 / +0,19385 |
| Winner médio / mediano | +0,66158 / +0,32337 | +1,32367 / +0,30262 |
| Loser médio / mediano | −0,26122 / −0,24712 | −0,59928 / −0,59747 |
| Payoff / maior série de losses / wins | 2,533 / 10 / 3 | 2,209 / 13 / 5 |
| DD realizado / duração média / mediana | 12,3605 / 26,66m / 13,68m | 29,5695 / 7,91m / 4,33m |
| Fees estimadas / resultado bruto de preços | 9,9590 / +2,0484 | 69,4404 / +119,2586 |
| Stop / trailing / max duração / portfólio | 85 / 18 / 5 / 0 | 141 / 3 / 1 / 0; outros 112 TP1 |

Gross PnL = `signed(exit-entry) × size × quanto`; net = gross − fees − funding. As colunas `gross_profit`/`gross_loss` do dashboard são somas de **net_pnl por sinal**, não lucro bruto antes de custos. Sharpe/Sortino **não reportados**: <2 dias de amostra live fechada, exposição variável/posições simultâneas, marcação de equity e cashflows não reconciliados; cálculo por trade seria enganoso. Average/median R indicativos só para 106 trades com `expected_risk` do sinal: −0,900 / −1,853; R usa risco *estimado ao stop do sinal*, não preço de fill, trailing, fees ou risco liquidado, portanto não é múltiplo R de auditoria da exchange.

## 5. LONG vs SHORT

| Lado | N | Vitória | PF | Expectativa | Win médio | Loss médio | Net | DD realizado | Fees | Stop | Trailing | Duração média |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| LONG | 48 | 14,58% | 0,266 | −0,16986 | +0,42239 | −0,27097 | −8,1532 | 8,1532 | 4,5964 | 85,4% | 10,4% | 27,16m |
| SHORT | 60 | 25,00% | 1,021 | +0,00404 | +0,77320 | −0,25234 | +0,2426 | 5,1324 | 5,3626 | 73,3% | 21,7% | 26,27m |

Neste período, LONG é responsável por mais que a perda líquida total; SHORT ~breakeven e concentrado em poucas operações, **não demonstrou edge robusto**. Não inferir que é sempre melhor vender: regimes, ativos e período diferem; seleção é condicional.

## 6. Performance por ativo

Todos os números abaixo são live do livro, inclusive recuperações. DD e fees em US$, duração em minutos. `L/S` mostra contagem e PnL LONG/SHORT.

| Ativo | N | Win% | PF | Exp. | Net | Fees | DD | Dur. | Stop% | L (n/net) | S (n/net) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| ADA | 19 | 26,3 | 1,30 | +0,074 | +1,405 | 1,822 | 3,291 | 21,4 | 73,7 | 9/−2,508 | 10/+3,913 |
| AVAX | 2 | 50,0 | 0,67 | −0,045 | −0,090 | 0,186 | 0,268 | 14,7 | 50,0 | 2/−0,090 | 0/— |
| BNB | 11 | 18,2 | 0,19 | −0,137 | −1,507 | 1,097 | 1,686 | 47,8 | 81,8 | 9/−1,092 | 2/−0,414 |
| BTW | 5 | 40,0 | 1,70 | +0,221 | +1,103 | 0,688 | 1,568 | 8,8 | 60,0 | 3/−0,091 | 2/+1,195 |
| DOGE | 13 | 15,4 | 0,69 | −0,068 | −0,888 | 1,245 | 2,554 | 36,8 | 84,6 | 6/−0,554 | 7/−0,334 |
| ETH | 19 | 10,5 | 0,22 | −0,121 | −2,302 | 1,478 | 2,302 | 31,5 | 84,2 | 6/−1,085 | 13/−1,217 |
| HYPE | 1 | 0,0 | 0 | −0,212 | −0,212 | 0,092 | 0,212 | 6,0 | 100 | 0/— | 1/−0,212 |
| LTC | 4 | 25,0 | 0,90 | −0,021 | −0,085 | 0,386 | 0,817 | 15,0 | 75,0 | 2/−0,481 | 2/+0,396 |
| PEPE | 17 | 17,6 | 0,22 | −0,171 | −2,915 | 1,395 | 2,915 | 20,0 | 82,4 | 6/−1,574 | 11/−1,341 |
| UNI | 1 | 0,0 | 0 | −0,374 | −0,374 | 0,098 | 0,374 | 3,2 | 100 | 0/— | 1/−0,374 |
| XRP | 13 | 23,1 | 0,41 | −0,102 | −1,332 | 1,196 | 1,485 | 27,2 | 76,9 | 5/−0,679 | 8/−0,653 |
| ZEC | 3 | 33,3 | 0,26 | −0,239 | −0,716 | 0,277 | 0,830 | 11,0 | 66,7 | 0/— | 3/−0,716 |

Piores perdas observadas: PEPE, ETH, BNB, XRP. ADA parece melhor apenas no agregado (LONG negativo); BTW 5 operações, inconclusivo. HYPE/UNI/AVAX/ZEC/LTC são pequenos demais para classificação estatística; nenhum par é declaradamente lucrativo por esta janela.

## 7. Score vs resultado

Vínculo aproximado `positions`→`signals` pelo mesmo ativo/lado e início até 5 segundos após sinal: 106/108 fechamentos, 2 recuperados sem sinal. Não interpretar como causalidade; filtros, tamanho, regime e saídas variam.

| Score | N | Win% | Exp. US$ | PF | Net US$ | MFE médio aproximado* | MAE médio aproximado* |
|---|---:|---:|---:|---:|---:|---:|---:|
| 55–59 | 44 | 13,6 | −0,067 | 0,692 | −2,944 | 0,294% (41 cobertos) | 0,164% |
| 60–64 | 28 | 14,3 | −0,206 | 0,147 | −5,761 | 0,132% (25) | 0,161% |
| 65–69 | 19 | 26,3 | −0,070 | 0,592 | −1,325 | 0,210% (19) | 0,148% |
| 70–74 | 7 | 28,6 | −0,118 | 0,391 | −0,829 | 0,249% (7) | 0,178% |
| 75–79 | 8 | 37,5 | +0,138 | 1,719 | +1,106 | 0,559% (8) | 0,242% |
| 80–84 / 85–89 / ≥90 | 0 | — | — | — | — | — | — |

*Candles parciais do período, não MFE/MAE completos; ver seção 11. Correlação score×net: Pearson **+0,061**, Spearman **+0,053** (106); score×MFE ~+0,173, score×MAE ~−0,025 (102 com candle, muito enviesados por gaps). Não há evidência suficiente de calibração preditiva robusta; a faixa 70–74 permanece negativa, portanto a relação por faixa não é monotônica. A partir de `≥55/60/65/70/75/80`: **106/62/34/15/8/0** trades; PF **0,566/0,472/0,830/1,096/1,719/—**; expectativa **−0,092/−0,110/−0,031/+0,018/+0,138/—**; win rate **18,9/22,6/29,4/33,3/37,5/—%**; DD realizado **12,36/7,46/2,86/1,21/1,27/—**. Esses subconjuntos **não** são contrafactuais: se não tivesse havido uma trade de score baixo, outros sinais teriam ocupado o slot, mudando toda a sequência. Não escolher threshold com base nesses 8–15 trades.

## 8. Componentes do score

As features originais estão no JSON `signals.metadata.indicators`; **sub-scores individuais e penalidade aplicada não são persistidos**, mas podem ser reconstituídos da versão do scorer se preservada. Exploração univariada em 106 trades: Spearman feature×net: ATR% −0,440, range5m −0,355, slippage estimado −0,336, spread −0,287, volume-ratio5m −0,107, BSR −0,067, OI delta +0,109, OBI +0,051, ADX +0,046, RSI −0,127, funding −0,136. Esses valores são **associações**, não poder preditivo comprovado: scores selecionados, ativo/lado confusores, múltiplas comparações e mercado variável. Trend por EMA/flow/OI não podem ser declarados úteis ou prejudiciais sem estratificar por direção e realizar OOS. Funding extremo (>0,0005 em módulo) não apareceu nestas 106; anti-FOMO por RSI extremo apareceu em 1; liquidações no código são coletadas como feature, mas **não têm peso explícito** em `_long_score/_short_score`. Não extrapolar efeito financeiro dessas features.

## 9. Candle aberto vs fechado

`CandidateSelector` usa o último candle da deque sem verificar encerramento; `CandleStore.add` substitui o candle do minuto ativo. **BUG-01 confirmado no código**. Em 2.697 minutos-ativo por símbolo após início live com snapshots, 28 cruzaram o threshold 55 dentro do minuto; 20 dos 106 trades vinculados ocorreram em minutos com cruzamento observado. Isso **não** determina quantos desapareceriam no fechamento: snapshots só registram scans quando bot está sem posições, e candles históricos foram sobrescritos pelo último estado. Oscilação do score mediana/percentil 90 dos minutos persistidos = 0, devido à amostragem, não prova estabilidade. Não há teste A/B confiável aberto vs fechado nem comparação PF/DD com esta base. Experimento futuro deve usar replay sem lookahead com snapshots intraminuto completos e book/flow reconstituíveis, ou coleta prospectiva de decisões shadow fechadas simultâneas.

## 10. Stop Loss

`calculate_stop` define stop a 1,5×ATR **limitado pela banda de 0,2% da entrada** quando `low_recent/high_recent` ausentes: LONG `max(price−1,5ATR, price×0,998)`; SHORT `min(price+1,5ATR, price×1,002)`; portanto não é sempre 1,5×ATR. Distância mediana ao stop registrado ~0,149%; razão mediana para ATR da feature ~1,45 nas trades com sinal; spread relativo por sinal pode ser zero/incorreto, impossibilitando razão estável. 85 stops; intervalo até stop: 5 <1m, 11 em 1–2m, 15 em 2–5m, 14 em 5–10m, 25 em 10–30m, 15 ≥30m. **31/85 (36,5%) em até 5min**. Não há evidência de que ampliar stop ajudaria: candles ausentes e trajetória intraminuto não permitem saber MAE *antes de vencer* versus primeiro toque no stop. Simular stop maior mantendo tamanho fixo aumenta perda máxima, não é teste neutro.

## 11. MFE / MAE

A análise `backtest/mfe_analysis.py` mede até **120min após a entrada**, inclusive após a saída, logo não mede MFE durante a posição e sua simulação é otimista. A ferramenta auxiliar restringe a vida da trade e obtém 102/108 com pelo menos um candle, porém **cobertura mediana 21,1% dos minutos** e candles de minutos de entrada/saída contêm movimentos possivelmente anteriores/posteriores ao fill. Medianas *observadas*: MFE 0,049%, MAE 0,148%; vencedoras MAE 0,319R, perdedoras MFE 0,209R (R estimado pelo stop inicial), **não são estimativas imparciais**. Das 102, 26 perdas tiveram candle que sugere ≥0,5R favorável, 15 ≥1R, 9 ≥1,5R e 7 ≥2R; pode haver inversão de ordem intraminuto ou candle posterior à saída. Não usar esses números como prova de que break-even/partials salvariam trades.

## 12. TP1 / TP2 / TP3

`risk/targets.py`: TP1=max(ATR, 0,20% da entrada), TP2=2× e TP3=3× a distância efetiva; no código atual TP1/TP2 não executam, TP3 ativa trailing. Nos candles incompletos de 102 trades com cobertura: ≥24 tocariam TP1 (7 com net negativo), ≥16 TP2 (0 negativo), ≥13 TP3 (0 negativo). São **limites inferiores aproximados com contaminação intraminuto**, não taxas reais; 18 fechamentos por trailing registrados mostram por si só que pelo menos houve ativação em mais casos do que os 13 identificados pelos candles. Parcial em TP1/TP2, break-even ou stop progressivo: **evidência insuficiente** para decidir; só comparar em replay fiel com trajetória temporal e custos de ordens parciais.

## 13. Trailing

18/108 fechamentos `trailing_stop` (+US$11,9666 líquidos); pelo menos 18 ativações implícitas, mas nem todas as ativações terminariam nesse motivo, e flag/peak não são persistidos. Em 17 desses com candle, MFE em dólares amostrado 19,2964, gross realizado 12,8758, captura agregada **~66,7%**. Incompletude de candles e resolução 1m impedem inferir devolução precisa e ativação tardia/cedo; o stop é local e o restart elimina trailing. `max_duration` também encerra trailing após 120min.

## 14. Reentradas

Primeiro stop anterior do **mesmo símbolo** seguido de abertura: <30s **9** trades, PnL subsequente +1,1443, win 44,4%; 30–60s 1/−0,1412; 1–2m 1/+0,3090; 2–5m 2/−0,5557; 5–10m 1/+0,2795; 10–30m 8/−1,0935. Amostras pequenas; não sustentam alegação de que reentradas <30s causam perda. O código não tem cooldown por símbolo após stop; `profit_cooldown`/`loss_cooldown` só atuam no ramo portfolio TP/SL, não no stop individual. Agrupar sequências stop→stop sem contabilizar mudanças de direção e exposição duplicaria causas; requer amostra maior.

## 15. Fees

Fees gravadas live **US$9,9590** (~US$0,0922/trade, ~0,99% da margem por round trip, 0,099% do notional de entrada US$10.062,23). Gross do preço **+US$2,0484**; net **−US$7,9106**. Fees são **~60,1%** da soma dos lucros brutos de trades com gross positivo e ~68,6% das perdas brutas negativas; comparar com `gross_profit` do dashboard é semanticamente diferente. Há algum edge bruto aparente nos preços registrados, mas **EDGE INSUFICIENTE PARA COBRIR CUSTOS** neste recorte; nem esse gross foi confirmado por extrato. Dois casos de recovery não têm taxa de entrada resgatada. Fee live é constante estimada 0,05%/lado; 108/108 posições têm funding=0. Recomputando fee teórica simétrica resultam US$10,0577 (vs 9,9590 gravado), diferença US$0,0987 concentrada em 2 recuperações. Não afirmar taxas/funding reais sem ledger da Gate.

## 16. Slippage

`estimate_slippage()` percorre `orderbook.asks` sempre, inclusive SHORT; não modela impacto bid de venda nem verifica preenchimento de todo o volume simulado. **BUG-02 confirmado**; financeiro exato indeterminável sem profundidade bid/ask histórica completa. Há também incompatibilidade de unidades: `slippage` é fração, comparada a `MAX_EXPECTED_SLIPPAGE_PCT=0.10` (10% efetivos, não 0,10%); `spread_pct` é convertido para porcentagem e comparado a `MAX_SPREAD_PCT×100` (5% efetivos, não 0,05%), embora o sub-score de book use outro limite. Entre 109 sinais desde o início live, 8 já traziam estimativa ask-side >0,10% e 2 >1%; isso **não demonstra** que a execução real excedeu esses níveis, apenas que o filtro pretendido aparentemente não os bloqueou. Nas 106 entradas com sinal, diferença `abs(fill_resposta−preço_sinal)` mediana **0,0150%**, média **0,0305%**, P90 **0,0508%**, máximo **0,6338%**; não equivale a slippage executável porque sinal deriva de candle e deslocamento de mercado até ordem. LONG: diferença assinada média +0,00184%; SHORT +0,00161% (venda favorável seria sinal maior ou menor conforme convenção; não calcular custo médio da média assinada). Não há preço/fill independente de saída; livro local usa `fill_price` ou fallback de sinal quando ausente.

## 17. Regime

`main.update_btc_regime` usa só 1m; a função alternativa `classify_btc_regime(df_1m,df_1h)` não é chamada. No live com sinal vinculado: BEARISH 43 trades, net −2,027; BULLISH 30, −5,396; NEUTRAL 33, −2,329. `BREAKOUT` e `BREAKDOWN` nunca gerados pelo caminho live, portanto os gates direcionais específicos desses estados ficam inativos. Mudanças por hora/tempo em regime não são reconstruíveis fielmente porque estado BTC não é persistido por tick/scan (só em sinais/log parcial). Comparação 15m/1h/4h exige histórico BTC contínuo, timestamps alinhados e candles fechados; não foi testada.

## 18. Overtrading

108 fechamentos em ~42h, 85 stops; a soma de stops **−US$21,9929** (decomposição descritiva), trailing +11,9666, duração +2,1157. Não atribuir PnL perdido ao número de trades sem contrafactual de sinal/slots/fees. Duração: 6 trades <1m (−1,376), 11 em 1–2m (−3,008), 16 em 2–5m (−2,597); 33/108 encerram em <5m, com −6,980 aproximados. A distribuição sugere custo/churn alto; não prova que filtrar horários resolve. Hora UTC: 02h 11 trades/−2,402; 08h 11/−1,807; 01h +3,855 sustentada por **apenas 2**; Brasília = UTC−3 para esse período, sem filtro por horário recomendado. Spread/volume por hora exigem alinhar snapshots e preservar representatividade.

## 19. Gestão de risco

`validate_position_size` nunca chamado; cinco trades BTW com margem **US$13,65–13,85** por posição em vez de US$10 planejados (+36–38%), devido ao mínimo de 1 contrato. `margin` deriva do preço do sinal, não do fill real. Sem cap independente de notional/margem total ou verificação robusta de disponível em live; 18 aberturas recusadas por margem insuficiente. Foram observadas 21 combinações de posições fechadas live simultâneas na mesma direção (contagem de pares, não apostas independentes); BTC beta/correlação não medíveis adequadamente com candles incompletos. `PortfolioRisk.update_price` usa fórmula com `size × margin/(entry×leverage)` em vez de `size × quanto`; a razão entre o coeficiente de PnL de risco e o real tem medianas por símbolo: ETH **0,03**, PEPE **0,02**, ADA **0,39**, DOGE **1,12**, BNB **1,30**. O tracker pode subestimar o risco aberto em ~97% para ETH; `PortfolioRisk.fees_total` também não recebe as taxas cobradas pelo broker. Isto compromete diretamente os gatilhos globais de +US$2/−US$5 e o PnL mostrado no dashboard, mesmo que cada posição tenha PnL correto no broker. Os limites USD observam PnL **aberto**, não DD acumulado; DD 12,36 > limite `MAX_PORTFOLIO_LOSS_USD=5` não implica violação dessa regra, mas revela que ela não é limite de perda acumulada. Os 231 ciclos sem `ended_at` não sustentam métricas de ciclo/cooldown.

## 20. Execução Gate.io

Market IOC `price=0`, `reduce_only=True` no close; `GateLiveBroker` assume `status=filled` e tamanho integral sem verificar `finish_as`, remanescente, position/order/trade ledger da Gate. `fill_price` da resposta é registrado na entrada; fechamento não salva order/fill, fee real ou funding. `recover_positions` recria posições com stop defensivo sem TP/trailing e `opened_at` do restart, gerando IDs/linhas duplicadas e perdendo custo de entrada. Runtime consulta posições **locais**, não a Gate; `close_exception` repete envio/alerta quando não existe posição ou size está diferente. `orders` não tem idempotency key; requisição HTTP com timeout pode ser preenchida e tratada como falha. Stop/trailing não são ordens nativas; internet/WS/processo/API indisponível = nenhuma proteção de saída do processo, com exposição até movimento adverso/liquidação. Impossível quantificar perda potencial exata sem extrato de posições e condições de margem/manutenção da Gate. Confirmar estado real fora desta auditoria é ação P0.

## 21. Bugs confirmados

| ID | Estado | Financeiro | Operacional | Evidência / mensuração |
|---|---|---|---|---|
| BUG-01 candle em formação | CONFIRMADO | MÉDIO (causal não quantificado) | MÉDIO | `selector.py` usa último candle; 28 symbol-minutes com cruzamento de score 55, comparação closed não reconstituível. |
| BUG-02 slippage SHORT pede asks | CONFIRMADO | MÉDIO (indeterminado) | BAIXO | `liquidity.py:65`; book bid histórico não preservado. |
| BUG-03 regime BTC só 1m | CONFIRMADO | MÉDIO (indeterminado) | BAIXO | `main.py:update_btc_regime`; função 1h não chamada, sem BREAKOUT/BREAKDOWN no live. |
| BUG-04 swing sem `low_recent/high_recent` | CONFIRMADO | MÉDIO (indeterminado) | BAIXO | `stop.py`; fallback `price` impõe banda 0,2%, stop mediano 0,149%. |
| BUG-05 validação sizing inativa | CONFIRMADO | ALTO | ALTO | 5 BTW com US$13,65–13,85 de margem, acima de US$10. |
| BUG-06 funding acumulado ausente | CONFIRMADO no código | INDETERMINADO | MÉDIO | 108/108 `funding=0`, sem extrato para quantificar débitos/créditos. |
| BUG-07 fees estimadas | CONFIRMADO | MÉDIO (indeterminado) | MÉDIO | 0,0005 hardcoded; fee teórica difere US$0,0987 com recuperações; sem fee Gate. |
| BUG-08 sem reconciliação runtime | CONFIRMADO | CRÍTICO potencial | CRÍTICO | ≥1.347 close exceptions, tamanho real divergente/posição ausente. |
| BUG-09 SL bot-side | CONFIRMADO | CRÍTICO potencial | CRÍTICO | Apenas IOC reduce-only enviado após preço cruzar stop; downtime não protegido. |
| BUG-10 epoch no banco versus ISO em memória | DESCARTADO como corrupção de tabela; CONFIRMADO no recovery temporal | MÉDIO possível | MÉDIO | Tipos de 371 linhas são epoch REAL; recovery reinicia relógio de 120m. |

Outros problemas confirmados: **BUG-11, cálculo do PnL global incorreto** (`risk/portfolio.py:42–57`; financeiro potencial ALTO, operacional ALTO; fator de PnL ETH ~0,03); **BUG-12, unidades de filtros de spread/slippage inconsistentes** (`features/liquidity.py:15–42`; financeiro potencial MÉDIO, operacional MÉDIO; 8/109 sinais >0,10% estimados); 5 positions sem fill novo por recovery, 0 fills de saída, `signals.status=pending` apesar de fills, `cycles.ended_at` nulo, ausência de idempotência. **Nenhuma linha dessa tabela prova isoladamente a causa das perdas financeiras**, exceto que taxas somadas ultrapassam o ganho bruto do período do livro.

## 22. Causa raiz

```text
PnL local live −US$7,9106 (associação contábil, não atribuição causal)
├─ Preço bruto +US$2,0484: seleção/saídas combinadas fracas no período
│  ├─ 85 stops: −US$21,9929 líquidos; 31 em <5m
│  ├─ 18 trailing: +US$11,9666 líquidos; 5 duração: +US$2,1157
│  ├─ LONG −US$8,1532; SHORT +US$0,2426 (sem inferir edge)
│  └─ Candle aberto/regime/stop possivelmente contribuem: impacto NÃO ISOLÁVEL
├─ Custos estimados −US$9,9590: excedem o ganho bruto de preços
├─ Dados: ausência de fills de saída, funding real e candles durante trade
└─ Controle/execução: ≥1.347 falhas de close; risco potencial NÃO MEDIDO
```

A decomposição por motivo é **descritiva** e mistura efeito da entrada com regra de saída. Mesmo eliminando fees artificialmente, o gross de preços é pequeno versus variação entre trades e depende de outliers: melhor trade +US$3,974; top 3 +US$6,761 e top 5 +US$8,826 (mais que o valor absoluto da perda líquida do período). P10/P25/P50/P75/P90 de PnL/trade: **−0,3379 / −0,2835 / −0,2236 / −0,1341 / +0,3176 US$**. Pior trade −0,830; cinco piores −2,870. Mais perdas pequenas do que ganhos frequentes e poucos runners sustentam o lado positivo; cauda de perdas observada não é maior que a de ganhos, mas não há garantia contra gaps/outages. Não declarar taxa de contribuição causal de cada bug sem experimento isolado.

## 23. Matriz de hipóteses

| Hipótese | Evidência | Confiança na hipótese causal | Impacto possível | Teste necessário / critério esperado |
|---|---|---|---|---|
| Custos removem edge bruto marginal | +2,048 gross vs 9,959 fees | Alta **neste livro** | Alto | Conciliar fees/funding reais; net após custos deve ser avaliado, não maximizar gross. |
| Estado local diverge da Gate | ≥1.347 rejects, size errado/empty | Alta para divergência, não para PnL | Crítico | Comparar IDs/size/orders/fills com extrato; inconsistências→0 sem ordens duplicadas. |
| LONG degrada live neste período | 48 trades PF 0,266 | Alta descritiva; baixa generalização | Alto | Teste OOS por regime/ativo, sem selecionar só lado melhor a posteriori. |
| Candle aberto causa stops rápidos | 31/85 stops <5m, 28 cruzamentos de 55 | Baixa causal | Médio | Shadow aberto vs fechado simultâneo, mesma janela e custos; comparar PF/expectancy/DD. |
| Stop banda 0,2%/ATR causa ruído | stop mediano 0,149%, 85 stops | Baixa causal | Médio | Replay tick/1m *com ordem intraminuto resolvida* e sizing de risco igual; comparação OOS. |
| Cooldown pós-stop evita perdas | 9 reentradas <30s renderam +1,144 | Não sustentada/contrária no bucket | Baixo–médio | A/B prospectivo ou replay fiel de slots; exigir net OOS superior. |
| Mais score implica melhor trade | Spearman +0,053, ≥70 n15 | Baixa | Médio | Calibração temporal em faixas com IC e mínimo de amostra; expectativa monotônica OOS. |
| Corrigir BTC 1h aumenta qualidade | Live só 1m | Indeterminada | Médio | Shadow com candles 15m/1h/4h fechados; medir trocas/regime e PnL OOS. |
| Parcial em TP1/TP2 reduz DD | hits subestimados por gaps | Indeterminada | Médio | Ledger intraminuto e simulação com fee extra, sem MFE futuro. |
| Filter SHORT por bid corrige custos | asks codificado | Alta no bug, baixa no retorno | Médio | L2 bid/ask no tempo do sinal; medir rejeições indevidas por lado e implementação sombra. |

## 24. Melhorias propostas

Somente cinco **candidatas isoladas**, sem implementação agora:
1. **P0 — Reconciliação + fail-safe**: validar exchange/local após cada order, periodicamente e no boot; preservar ID/size/custo; pausar novas entradas se divergência; confirmar manualmente estado atual primeiro. Testar sem dinheiro ou micro-exposição controlada.
2. **P0 — proteção nativa + fill/fee/funding auditáveis**: ordens de proteção exchange-side com reconciliação de atualizações; capturar fills e taxas de ambas as pontas e funding. Testar separadamente da lógica de sinal, inclusive falha de processo/restart.
3. **P0 — limite efetivo de sizing/exposição + idempotência**: validar mínimo contratual contra US$10 antes de ordem, saldo disponível/size real, client order ID estável; impedir oversize/duplicações. Sem alterar alavancagem.
4. **P1 — testar candle fechado** mantendo scorer/pesos/risco iguais em shadow e replay causal; só adotar se superar baseline OOS após custos.
5. **P1/P2 — calibrar score e gestão de saídas depois de dados íntegros**: testes separados de score por direção/regime e, só posteriormente, parcial/breakeven/trailing; nenhum threshold escolhido retrospectivamente.

BUG-02 (bid SHORT), regime BTC, cooldown e stops entram na fila de experimentos isolados; não são prescrições de lucro.

## 25. Experimentos

| Teste | Mudança isolada futura | Controle e medição | Decisão |
|---|---|---|---|
| 0 | Baseline congelado acima | Segmento live, extrato Gate, definições idênticas | Não usar paper como controle live. |
| 1 | Saneamento contábil/execução (uma falha por vez) | Mesmo sinal, verificar extrato, sizing e close; zero mismatches | Segurança primeiro; não comparar PF de livros incompatíveis. |
| 2 | Candle fechado apenas | Shadow em tempo real com mesmos universos, latência e custos | Exigir melhor PF/expectancy/DD OOS, n suficiente. |
| 3 | Cooldown pós-stop por símbolo | Mesmo fluxo de candidatos, re-simular slots bloqueados | Testar se net evitado > net das oportunidades perdidas. |
| 4 | BTC regime 15m/1h/4h | Candles fechados e state snapshots, sem olhar futuro | Frequência/estabilidade e métricas OOS, não melhor janela histórica. |
| 5 | TP/parcial/BE/trailing | Cada variante separada; simular caminho e fee extra | Comparar risco, PF, captura, taxas e tempo de capital. |

Congelar critérios, fee schedule, universo e janela antes da comparação; parametrização escolhida sem hindsight.

## 26. Backtesting

`backtest/replay.py` atualmente não replica o live: BSR/CVD neutralizados, snapshot histórico aproximado, scans a cada 5 **candles** (live 5 segundos), fills/slippage aproximados e regras de saída/recuperação não equivalentes. `backtest/mfe_analysis.py` mede após a saída e usa MFE conhecido no futuro para simular ganhos — **não** serve como prova de lucro. Qualquer pesquisa deve garantir: timestamp de disponibilidade da feature ≤ timestamp de decisão; candle apenas fechado no braço alternativo; book/flow coletado em tempo real; fills/timeouts/fees modelados de forma conservadora; nenhuma alteração em `trading.db` pelo replay. A base atual é insuficiente para contrafactual credível de closed candles, ATR stop e TP/trailing.

## 27. Walk-forward

Particionamento cronológico proposto, **não aplicado** aos ~42h live: período inicial TRAIN para formular hipótese, bloco posterior VALIDATION para uma única decisão, OOS futuro intocado para aprovação. Purge/embargo de pelo menos horizonte de permanência e correlação de posições simultâneas; agrupar por episódio/ativo e por dia, não tratar trades simultâneas como independentes. Rodar janelas rolantes apenas quando houver múltiplos regimes e centenas de trades **por braço** com ledger confiável. Nesta amostra, qualquer split tornaria OOS demasiado curto; não declarar significância.

## 28. Critérios de aprovação

Para bug de segurança: sem posição órfã, divergência de size/fill/fee detectada e tratada, stop protetivo verificado na Gate, recuperação após crash, nenhuma ordem duplicada; falhas exigem pausa controlada. Para hipótese financeira: comparar mesmo período e capital inicial com baseline e custos **reais**, exigir PF>1, expectativa líquida>0, DD/exposição aceitáveis, estabilidade por tempo/direção/ativo, número adequado de trades e consistência no OOS; reportar incerteza e perdas extremas. Lucro absoluto isolado não basta. A impossibilidade atual de fechar posições e conciliar extrato é veto de qualidade do experimento.

## 29. Roadmap P0/P1/P2/P3

- **P0 bugs/segurança:** confirmar manualmente exposição Gate; reconciliar posições/order sizes e bloquear entradas em mismatch; stops nativos validados; fills/fees/funding de saída; idempotência e sizing máximo; logs sem segredos. Cada alteração separada e testada.
- **P1 sinal:** completar market data e versionar features; shadow de candle fechado; score calibration OOS por direção e contexto; regime multi-timeframe se mensurável.
- **P2 trade:** reconstruir MFE/MAE sem lookahead; então avaliar isoladamente stop, partial, break-even e trailing respeitando 120m e custo adicional.
- **P3 portfólio/pesquisa:** correlação de exposições, limite de capital/risco agregado, cooldown pós-stop apenas se evidência; pesquisa multiativo/ML só após dados confiáveis.

## 30. Próximos passos

1. **Antes de confiar no dashboard**, conferir diretamente na Gate posições reais/ordens condicionais/size e saldo, confrontando as quatro linhas locais abertas não excluídas e erros `empty position`. Esta auditoria não acessou a conta.
2. Exportar em procedimento autorizado o extrato de fills, posições, taxas e funding da Gate com timestamps para reconciliação — sem segredos no documento.
3. Congelar um baseline por modo/versão de estratégia e corrigir persistência de candles em posição, decisões/score/stop/TP/trailing e ciclo de vida de ordens. Recuperações devem referenciar a posição original, não duplicar trades.
4. Reexecutar `venv/Scripts/python analysis/analyze_performance.py` sobre banco congelado; comparar quantitativos com este documento; diferenças podem ser de escrita live posterior.
5. Só então obter dados prospectivos e aprovar testes isolados. Até haver extrato confiável e período OOS suficiente, afirmar apenas **ausência de edge demonstrado** nesta janela, não ausência definitiva de edge.

**Fontes do código:** `src/main.py` (bootstrap, trading_loop, persistência/scan e BTC); `src/strategy/selector.py`, `scorer.py`; `src/market/candles.py`; `src/features/liquidity.py`; `src/risk/stop.py`, `targets.py`, `position_size.py`, `portfolio.py`; `src/portfolio/manager.py`; `src/execution/gate_live.py`, `paper.py`; `src/storage/database.py`, `repository.py`; `src/monitoring/metrics.py`; `backtest/replay.py`, `mfe_analysis.py`. Esta é uma auditoria do **livro local**, não uma certificação do resultado da exchange.
