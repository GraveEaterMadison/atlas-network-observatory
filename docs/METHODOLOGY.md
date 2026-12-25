# Methodology

## Data
- Probes: connected, public RIPE Atlas probes in one ATLAS snapshot (identified by SHA-256).
- Population: World Bank SP.POP.TOTL for 2025, via github.com/datasets/population, stored in `collector/population.csv`. Country codes via github.com/datasets/country-codes.

## Measures
- **Probes per million**: probes / population x 1,000,000.
- **Effective networks**: inverse Herfindahl index of probes across IPv4 ASNs.
- **Largest network share**: share of probes with an IPv4 ASN that are in the most common one.
- **IPv6 share**: share of probes reporting an IPv6 ASN. It does not show that IPv6 is reachable.
- **Gini**: population-weighted Gini coefficient of probes per person across economies.
- **Shortfall**: max(0, proportional share of matched probes - observed probes), rounded.

## Limitations
- Population is not Internet users or eyeball networks.
- Some territories have no figure in the source (for example Taiwan). Their probes are listed but excluded from population measures; `unmatched_codes` names them.
- A snapshot is a paginated read of a live API, not an instant.
- These are descriptions of platform coverage. They do not show censorship, outages or network quality.

## Related work
- Sermpezis, Prehn, Kostoglou, Flores, Vakali, Aben. Bias in Internet Measurement Platforms. arXiv:2307.09958.
- RIPE Atlas population coverage: https://sg-pub.ripe.net/petros/population_coverage/

## Reproduce
    python -m collector.coverage --snapshot data/observatory.json --output coverage
