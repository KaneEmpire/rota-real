# Rota Real (beta)

Página gratuita que compara o melhor preço para comprar, vender e trocar stablecoins de real (BRLA, BRZ, BRLV, BRS, BRL1) em Polygon, Base e Solana.

- Só leitura: não negocia, não custodia, não usa carteira nem chaves.
- Cotações: KyberSwap (Polygon, Base) e Jupiter (Solana); dólar de referência: AwesomeAPI, depois Yahoo Finance e Coinbase; PTAX (Banco Central) como última reserva.
- Atualização: GitHub Actions a cada ~15 minutos (`.github/workflows/collect.yml`).

## Rodar localmente
```
python -m unittest discover -s tests
python collector/collect.py --print
python -m http.server 8795 --directory site
```

Não é recomendação de investimento.
