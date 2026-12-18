# Bash completion for the yamm-* commands and the `yamm` shortcut for the Docker commands.
#
# Load it in ~/.bashrc (after bash-completion):
#
#   source ~/projects/YetAnotherMediaManager/scripts/yamm-completion.bash
#
# Completes the yamm-* tools (options, catalogs, folders, backup archives): called
# directly, as `uv run yamm-…`, and inside the container through `yamm exec|run yamm-…`.
#
# `yamm` runs the usual docker compose commands in the project folder, from anywhere:
#
#   yamm up | db | down | stop | start | restart | ps | logs [-f] [service]
#   yamm pull | update | build | version | status
#   yamm exec yamm-… (running container) | yamm run yamm-… (own container, server stopped)
#   yamm psql [catalog] | yamm shell | yamm cd
#
# YAMM_DIR names the project folder (default: the folder this file lies in, one up).

shopt -s extglob

YAMM_DIR="${YAMM_DIR:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}"

_YAMM_TOOLS=(
    yamm-analyse yamm-backup yamm-catalog yamm-catalog-audit yamm-catalog-check
    yamm-catalog-export yamm-darktable-import yamm-darktable-info yamm-db yamm-exchange yamm-image-check
    yamm-initdb yamm-prompts-import yamm-relocate yamm-rename yamm-reset yamm-restore
    yamm-setup yamm-thumbnails yamm-upscale yamm-upscale-agent yamm-version
)

# options of each tool; the last word after "|" says what its positional arguments are
declare -gA _YAMM_OPTS=(
    [yamm-analyse]="-c --config --catalog --originals --clip --clip-only|"
    [yamm-backup]="-c --config --catalog --all --dir --no-embeddings|"
    [yamm-catalog-audit]="--no-files --limit --json --catalog|"
    [yamm-catalog-check]="--no-thumbnails -w --workers --catalog|"
    [yamm-catalog-export]="--json --xmp --folder -r --recursive --tag --any --catalog|"
    [yamm-darktable-import]="--catalog|"
    [yamm-darktable-info]="--library --data --check-files|"
    [yamm-exchange]="--ids --folder -r --recursive --tag --any --originals --catalog|exchange"
    [yamm-db]="-c --config --catalog --all --after-days --jobs-days --dry-run --no-backup --force --table|db"
    [yamm-image-check]="-n --no-recursive -w --workers --max-megapixels -l --list -v --verbose|paths"
    [yamm-initdb]="-c --config --catalog|"
    [yamm-prompts-import]="-r --recursive --force --catalog|dirs"
    [yamm-relocate]="-m --move -c --config --catalog -n --dry-run --force --no-backup -y --yes|paths"
    [yamm-rename]="-r --recursive --keep-post-ids --keep-hashes --apply --json --all -c --config --catalog --no-backup -y --yes|dirs"
    [yamm-reset]="-c --config --catalog --embeddings --cache --no-backup -y --yes|"
    [yamm-restore]="-c --config --catalog --list --verify -y --yes --force --ignore-version|dump"
    [yamm-setup]="--force|setup"
    [yamm-thumbnails]="--catalog --host --port|"
    [yamm-upscale]="-r --recursive -o --output-dir -n --model -s --scale -f --format --overwrite --dry-run --no-db --catalog|paths"
    [yamm-upscale-agent]="|"
    [yamm-version]="|"
)

declare -gA _YAMM_CATALOG_OPTS=(
    [list]="|"
    [create]="--color --kind --protect-files --folder-split --hotfolder --folder-limit --embeddings-from --tags-from --skip-tag --use|"
    [tags]="--skip-tag --dry-run|catalogs"
    [set]="--name --color --kind --protect-files --no-protect-files --folder-split --no-folder-split --hotfolder --no-hotfolder --folder-limit|catalog"
    [use]="|catalog"
    [delete]="-y --yes --no-backup|catalog"
)

_YAMM_COMMANDS="up db down stop start restart ps logs pull update build version status exec run psql shell cd help"

# the catalogs' databases (--catalog takes the name or the database), read from the
# PostgreSQL container; test databases left out
_yamm_catalogs() {
    docker exec yamm-postgres psql -U "$(_yamm_env POSTGRES_USER yamm)" -d postgres -Atc \
        "SELECT datname FROM pg_database WHERE datname LIKE 'yamm%' AND datname NOT LIKE '%\_test' ORDER BY 1" \
        2>/dev/null
}

# a value from the project's .env, or the default
_yamm_env() {
    local value
    value=$(sed -n "s/^$1=//p" "$YAMM_DIR/.env" 2>/dev/null | tail -n 1)
    printf '%s\n' "${value:-$2}"
}

_yamm_files() {  # $1: current word, $2: glob of files to offer (empty: every file)
    local IFS=$'\n'
    compopt -o filenames 2>/dev/null
    if [[ -n $2 ]]; then
        COMPREPLY=($(compgen -d -- "$1") $(compgen -f -X "!$2" -- "$1"))
    else
        COMPREPLY=($(compgen -f -- "$1"))
    fi
}

_yamm_dirs() {
    local IFS=$'\n'
    compopt -o filenames 2>/dev/null
    COMPREPLY=($(compgen -d -- "$1"))
}

# complete the tool in words[$1..] (the tool's name at $1); cur/prev from the caller
_yamm_tool() {
    local start=$1 tool=${words[$1]} spec opts kind i sub=""
    if [[ $tool == yamm-catalog ]]; then
        for ((i = start + 1; i < cword; i++)); do
            [[ ${words[i]} != -* && ${words[i - 1]} != @(-c|--config) ]] && { sub=${words[i]}; break; }
        done
        if [[ -z $sub ]]; then
            if [[ $prev == @(-c|--config) ]]; then _yamm_files "$cur"; return; fi
            COMPREPLY=($(compgen -W "list create tags set use delete -c --config -h --help" -- "$cur"))
            return
        fi
        spec=${_YAMM_CATALOG_OPTS[$sub]}
    else
        spec=${_YAMM_OPTS[$tool]-}
    fi
    opts="${spec%|*} -h --help"
    kind=${spec##*|}

    case $prev in
        --catalog | --embeddings-from | --tags-from)
            COMPREPLY=($(compgen -W "$(_yamm_catalogs)" -- "$cur")); return ;;
        -c | --config) _yamm_files "$cur" "*.@(json|conf)"; return ;;
        --library | --data) _yamm_files "$cur" "*.db"; return ;;
        --dir | -o | --output-dir | --folder) _yamm_dirs "$cur"; return ;;
        --json)
            [[ $tool == yamm-catalog-export ]] && { _yamm_files "$cur" "*.json"; return; } ;;
        --kind) COMPREPLY=($(compgen -W "generative digital_art photo mixed" -- "$cur")); return ;;
        -s | --scale) [[ $tool == yamm-upscale ]] && { COMPREPLY=($(compgen -W "2 3 4" -- "$cur")); return; } ;;
        -f | --format) [[ $tool == yamm-upscale ]] && { COMPREPLY=($(compgen -W "jpg png webp" -- "$cur")); return; } ;;
        --color | --name | --tag | --skip-tag | --limit | -w | --workers | --host | --port | \
            --after-days | --jobs-days | --table | --folder-limit | --max-megapixels | --model)
            return ;;
        -n)
            [[ $tool == yamm-upscale ]] && return ;;
    esac

    if [[ $cur == -* ]]; then
        COMPREPLY=($(compgen -W "$opts" -- "$cur"))
        return
    fi
    case $kind in
        db) COMPREPLY=($(compgen -W "status analyze vacuum prune reindex compact maintain" -- "$cur")) ;;
        setup) COMPREPLY=($(compgen -W "linux windows-wsl" -- "$cur")) ;;
        catalog | catalogs) COMPREPLY=($(compgen -W "$(_yamm_catalogs)" -- "$cur")) ;;
        dump) _yamm_files "$cur" "*.dump" ;;
        exchange)
            if ((cword == start + 1)); then
                COMPREPLY=($(compgen -W "export import" -- "$cur"))
            else
                _yamm_files "$cur"
            fi ;;
        dirs) _yamm_dirs "$cur" ;;
        paths) _yamm_files "$cur" ;;
        *) COMPREPLY=($(compgen -W "$opts" -- "$cur")) ;;
    esac
}

_yamm_tool_complete() {
    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD - 1]}
    local -a words=("${COMP_WORDS[@]}")
    local cword=$COMP_CWORD
    _yamm_tool 0
}

# `uv run yamm-…`; everything else goes to uv's own completion, if one was loaded before
_YAMM_UV_PREVIOUS=$(complete -p uv 2>/dev/null | sed -n 's/.* -F \([^ ]*\) .*/\1/p')
[[ $_YAMM_UV_PREVIOUS == _yamm_uv ]] && _YAMM_UV_PREVIOUS=""

_yamm_uv() {
    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD - 1]}
    local -a words=("${COMP_WORDS[@]}")
    local cword=$COMP_CWORD
    if [[ ${words[1]} == run && $cword -ge 2 ]]; then
        if ((cword == 2)) && [[ $cur == y* ]]; then
            COMPREPLY=($(compgen -W "${_YAMM_TOOLS[*]}" -- "$cur"))
            return
        fi
        if [[ ${words[2]} == yamm-* ]] && ((cword > 2)); then
            _yamm_tool 2
            return
        fi
    fi
    if [[ -n $_YAMM_UV_PREVIOUS ]]; then
        "$_YAMM_UV_PREVIOUS" "$@"
    elif ((cword == 1)); then
        COMPREPLY=($(compgen -W "run sync add remove lock tree tool python pip venv self version" -- "$cur"))
    else
        _yamm_files "$cur"
    fi
}

# --- the yamm shortcut ---------------------------------------------------------------

_yamm_compose() {
    (cd "$YAMM_DIR" && docker compose --profile app "$@")
}

yamm() {
    local command=${1:-help}
    shift 2>/dev/null
    case $command in
        up) _yamm_compose up -d "$@" ;;
        db) (cd "$YAMM_DIR" && docker compose up -d postgres "$@") ;;
        down) _yamm_compose down "$@" ;;
        stop) _yamm_compose stop "${@:-yamm}" ;;
        start) _yamm_compose start "${@:-yamm}" ;;
        restart) _yamm_compose restart "${@:-yamm}" ;;
        ps) _yamm_compose ps "$@" ;;
        logs)
            if [[ " $* " != *" "[a-z]* ]]; then
                _yamm_compose logs --tail 200 "$@" yamm
            else
                _yamm_compose logs --tail 200 "$@"
            fi ;;
        pull) _yamm_compose pull yamm "$@" ;;
        update)
            (cd "$YAMM_DIR" && git pull --ff-only) &&
                _yamm_compose pull yamm && _yamm_compose up -d && yamm version ;;
        build)
            (cd "$YAMM_DIR" && YAMM_VERSION=$(uv run yamm-version) docker compose --profile app build yamm "$@") ;;
        version)
            printf 'Projekt:   %s\n' "$(cd "$YAMM_DIR" && git describe --tags --always 2>/dev/null)"
            printf 'Container: %s\n' "$(_yamm_compose exec -T yamm yamm-version 2>/dev/null || echo 'läuft nicht')" ;;
        status)
            docker ps -a --filter name=yamm --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}' ;;
        exec) _yamm_compose exec yamm "$@" ;;
        run) _yamm_compose run --rm yamm "$@" ;;
        psql)
            docker exec -it yamm-postgres psql -U "$(_yamm_env POSTGRES_USER yamm)" \
                -d "${1:-$(_yamm_env POSTGRES_DB yamm)}" ;;
        shell) _yamm_compose exec yamm bash ;;
        cd) cd "$YAMM_DIR" || return ;;
        help | -h | --help)
            cat <<'EOF'
yamm up              YAMM und PostgreSQL starten (docker compose --profile app up -d)
yamm db              nur PostgreSQL starten (YAMM läuft nativ)
yamm down            alles stoppen und die Container entfernen (Daten bleiben)
yamm stop|start|restart [dienst]   den YAMM-Container (Vorgabe: yamm)
yamm ps | status     Container und ihr Zustand
yamm logs [-f] [dienst]            die letzten 200 Zeilen (Vorgabe: yamm)
yamm pull            das Image von GHCR holen
yamm update          git pull, Image holen, neu starten, Version zeigen
yamm build           das Image hier bauen (mit YAMM_VERSION)
yamm version         Version des Projektordners und des Containers
yamm exec yamm-…     Befehl im laufenden Container
yamm run yamm-…      Befehl in eigenem Container (z.B. bei gestopptem Server)
yamm psql [katalog]  psql auf eine Katalog-Datenbank
yamm shell           bash im YAMM-Container
yamm cd              in den Projektordner wechseln
EOF
            ;;
        *) echo "yamm: unbekannter Befehl '$command' (yamm help)" >&2; return 2 ;;
    esac
}

_yamm_complete() {
    local cur=${COMP_WORDS[COMP_CWORD]} prev=${COMP_WORDS[COMP_CWORD - 1]}
    local -a words=("${COMP_WORDS[@]}")
    local cword=$COMP_CWORD
    if ((cword == 1)); then
        COMPREPLY=($(compgen -W "$_YAMM_COMMANDS" -- "$cur"))
        return
    fi
    case ${words[1]} in
        exec | run)
            if ((cword == 2)); then
                COMPREPLY=($(compgen -W "${_YAMM_TOOLS[*]} bash" -- "$cur"))
            elif [[ ${words[2]} == yamm-* ]]; then
                _yamm_tool 2
            fi ;;
        psql) ((cword == 2)) && COMPREPLY=($(compgen -W "$(_yamm_catalogs)" -- "$cur")) ;;
        logs) COMPREPLY=($(compgen -W "-f --follow --tail --since --timestamps yamm postgres" -- "$cur")) ;;
        stop | start | restart) COMPREPLY=($(compgen -W "yamm postgres" -- "$cur")) ;;
        up) COMPREPLY=($(compgen -W "--force-recreate --no-deps yamm postgres" -- "$cur")) ;;
        down) COMPREPLY=($(compgen -W "--remove-orphans" -- "$cur")) ;;
        build) COMPREPLY=($(compgen -W "--no-cache --pull" -- "$cur")) ;;
    esac
}

complete -F _yamm_complete yamm
complete -F _yamm_tool_complete "${_YAMM_TOOLS[@]}"
complete -F _yamm_uv uv
