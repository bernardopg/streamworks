#!/usr/bin/env bash
# Q80AA: somente os comandos explícitos de aparelho iniciam uma conexão.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
out=$root/build/tizen
config=${XDG_CONFIG_HOME:-$HOME/.config}/streamworks/tizen/device.env
if [[ -f $config ]]; then
    # shellcheck source=/dev/null
    source "$config"
fi
sdk=${TIZEN_SDK:-$HOME/tizen-studio}
if [[ -z ${TIZEN_SDK:-} && ! -d $sdk ]]; then
    sdk=$HOME/.local/share/streamworks-tizen/data
fi
export PATH="$sdk/tools:$sdk/tools/ide/bin:$PATH"
app=SwTvQ80A01.StreamWorks
package=SwTvQ80A01
fail() { printf '%s\n' "$*" >&2; exit 1; }
build() {
    local schema="$sdk/platforms/tizen-6.0/tv-samsung/schemas/widgets.xsd"
    if [[ -f $schema ]] && command -v xmllint >/dev/null; then
        xmllint --nonet --noout --schema "$schema" "$root/apps/tizen/config.xml"
    fi
    node "$root/apps/tizen/build.mjs"
}
certificates() {
    local cm="$sdk/tools/certificate-manager" downloads="$HOME/.local/share/streamworks-tizen/downloads"
    local zip="$downloads/tizen-certificate-extension_2.0.75.zip" response
    [[ -x $cm/certificate-manager ]] || fail 'Instale o Certificate Manager no Tizen Studio.'
    if [[ $sdk == "$HOME/.local/share/streamworks-tizen/data" && -f $zip ]] &&
        ! compgen -G "$cm/plugins/org.tizen.common.cert_*.jar" >/dev/null; then
        # O aceite da licença e o login são pessoais. Nenhuma chave passa pelo script.
        [[ -t 0 ]] || fail 'Execute em um terminal para revisar os termos da Samsung.'
        echo "49f1aa8697e1c98a70a47c4ed232a29538340167bd9cceb121c7bea755045303  $zip" | sha256sum -c -
        more "$downloads/terms.txt"
        read -r -p 'Se concordar com os termos da Samsung, digite ACEITO para ativar a extensão: ' response
        [[ $response == ACEITO ]] || fail 'Extensão não ativada.'
        local tmp
        tmp=$(mktemp)
        unzip -p "$zip" binary/cert-add-on_2.0.75_ubuntu-64.zip >"$tmp"
        unzip -oq "$tmp" 'data/tools/certificate-manager/*' -d "$sdk/.."
        rm -f "$tmp"
    fi
    cd "$cm"
    GDK_BACKEND=x11 SWT_GTK3=1 ./certificate-manager
}
check_widget() {
    local file=$1
    unzip -tq "$file" author-signature.xml signature1.xml >/dev/null ||
        fail 'Assinatura incompleta. Verifique o perfil Samsung e o certificado de distribuidor.'
    unzip -p "$file" config.xml | grep -F "id=\"$app\"" >/dev/null || fail 'Pacote diferente do StreamWorks.'
}
sign() (
    [[ -n ${TIZEN_PROFILE:-} ]] || fail "Configure TIZEN_PROFILE em $config. O perfil padrão só serve no emulador."
    build
    mkdir -p "$out/signed"
    local staging
    staging=$(mktemp -d "$out/sign.XXXXXX")
    trap 'rm -rf "$staging"' EXIT
    cp -R "$out/widget" "$staging/app"
    tizen package -t wgt -s "$TIZEN_PROFILE" -o "$staging" -- "$staging/app"
    check_widget "$staging/StreamWorks.wgt"
    mv "$staging/StreamWorks.wgt" "$out/signed/StreamWorks.wgt"
)
connect() {
    [[ ${TIZEN_TV_IP:-} =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || fail "Configure TIZEN_TV_IP em $config."
    serial=$TIZEN_TV_IP:26101
    sdb connect "$serial"
    sdb devices | awk -v tv="$serial" '$1 == tv && $2 == "device" {ok=1} END {exit !ok}' ||
        fail 'TV indisponível. Confira a rede, o modo desenvolvedor e o IP do computador.'
}
install_widget() {
    local file
    file=$(realpath "$1")
    [[ -f $file && $file == *.wgt ]] || fail 'Informe um .wgt assinado.'
    check_widget "$file"
    connect
    tizen install -n "$(basename "$file")" -s "$serial" -- "$(dirname "$file")"
    tizen run -p "$package" -s "$serial"
}
first_install() {
    [[ -t 0 ]] || fail 'Abra um terminal na rede da TV para a primeira instalação.'
    if [[ -z ${TIZEN_TV_IP:-} ]]; then
        read -r -p 'IPv4 da Samsung ligada e em modo desenvolvedor: ' TIZEN_TV_IP
    fi
    connect
    if [[ -z ${TIZEN_PROFILE:-} ]]; then
        echo 'DUID para o distribuidor Samsung. Não compartilhe este valor.'
        sdb -s "$serial" shell 0 getduid
        echo 'Crie o perfil Samsung TV, salve e feche o Certificate Manager.'
        (certificates)
        tizen security-profiles list
        read -r -p 'Nome do perfil Samsung TV criado: ' TIZEN_PROFILE
    fi
    sign
    # A configuração só recebe endereço e nome do perfil, nunca a chave ou o DUID.
    umask 077
    mkdir -p "$(dirname "$config")"
    printf '\nTIZEN_TV_IP=%q\nTIZEN_PROFILE=%q\n' "$TIZEN_TV_IP" "$TIZEN_PROFILE" >>"$config"
    chmod 600 "$config"
    install_widget "$out/signed/StreamWorks.wgt"
}
case ${1:-help} in
    setup) first_install ;;
    build) build ;;
    test)
        if [[ -z ${TV_CADDY:-} ]] && ! command -v caddy >/dev/null; then
            tools=$(mktemp -d)
            trap 'rm -rf "$tools"' EXIT
            image=$("$root/tools/ci/ci_image.sh" caddy)
            container=$(docker create "$image")
            trap 'docker rm "$container" >/dev/null; rm -rf "$tools"' EXIT
            # A capacidade de abrir portas privilegiadas não é usada pelo teste.
            docker cp "$container:/usr/bin/caddy" - | tar -xO >"$tools/caddy"
            chmod +x "$tools/caddy"
            export TV_CADDY="$tools/caddy"
        else
            export TV_CADDY=${TV_CADDY:-$(command -v caddy)}
        fi
        cd "$root/apps/tizen"
        npm test
        ;;
    doctor)
        node --version
        ffmpeg -version | head -n 1
        sdb version
        tizen version
        tizen security-profiles list
        ;;
    certificates) certificates ;;
    package) sign ;;
    install)
        if [[ -n ${2:-} ]]; then install_widget "$2"
        else sign; install_widget "$out/signed/StreamWorks.wgt"; fi
        ;;
    connect) connect ;;
    duid) connect; sdb -s "$serial" shell 0 getduid ;;
    logs) connect; sdb -s "$serial" dlog ;;
    debug) connect; sdb -s "$serial" shell 0 debug "$app" ;;
    run) connect; tizen run -p "$package" -s "$serial" ;;
    uninstall) connect; tizen uninstall -p "$package" -s "$serial" ;;
    *) fail 'Uso: tizen_device.sh setup|doctor|build|test|certificates|package|connect|duid|install [arquivo.wgt]|run|debug|logs|uninstall' ;;
esac
