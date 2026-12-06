# ════════════════════════════════════════════════════════
# 🛡️ Guardas de decisión de modo (compartidas)
# ════════════════════════════════════════════════════════
# Regla: el ML puede corregir/modificar el modo solo si el resultado es
# seguro respecto al régimen auto. Nunca debe escalar un mercado bajista
# a LATERAL/BULL/LATERAL_BULL/VOLATILE_BULL, porque esas etiquetas de
# corto plazo pueden disparar un override en un mercado bajista (bug
# original: allowlist evaluaba $MARKET_MODE en lugar de $ML_MODE).
# ════════════════════════════════════════════════════════

mode_allowed_for_override() {
    local current="${1:-}"
    local candidate="${2:-}"

    # Allowlist de modos que el ML puede aplicar como override.
    # LATERAL_BULL queda fuera a propósito: es una etiqueta de corto plazo
    # y no debe usarse para escalar un régimen.
    case "$candidate" in
        BULL|LATERAL|BEAR|VOLATILE_BULL|VOLATILE_BEAR) ;;
        *) return 1 ;;
    esac

    case "$current" in
        BEAR|VOLATILE_BEAR|UNKNOWN)
            # Régimen bajista (o desconocido): solo mantener el mismo
            # riesgo. Ni LATERAL (size 15 / TP 2.5-7) ni alcistas.
            case "$candidate" in
                BEAR|VOLATILE_BEAR) return 0 ;;
                *) return 1 ;;
            esac
            ;;
        *)
            # Modo neutro/alcista: permitir los modos estándar, incluida
            # la de-escalada a BEAR.
            return 0
            ;;
    esac
}