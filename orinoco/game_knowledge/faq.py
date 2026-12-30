"""Small, curated answers for common game-administration questions.

Entries are deterministic and carry their source. Unknown questions fall through
to normal research/inference rather than being guessed here.
"""
from __future__ import annotations

import re
import unicodedata


def _normalise(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\\W_]+", value, flags=re.UNICODE))


_BEDROCK_RULES = (
    (
        ("turn off fire spread", "disable fire spread", "stop fire spreading",
         "stop fire spread", "prevent fire spread", "fire spread command",
         "fire spreading command", "atal fire spread"),
        "dofiretick", "fire spreading", "lledaeniad tân", "false",
        "true",
    ),
    (
        ("keep inventory", "keep items after death", "keep my items when i die",
         "cadw rhestr eiddo", "cadw eitemau ar ôl marw"),
        "keepinventory", "keeping a player's inventory after death",
        "cadw rhestr eiddo chwaraewr ar ôl marw", "true", "false",
    ),
    (
        ("stop mob spawning", "disable mob spawning", "turn off mob spawning",
         "prevent mobs spawning", "atal silio mobs", "diffodd silio mobs"),
        "domobspawning", "natural mob spawning", "silio mobs naturiol",
        "false", "true",
    ),
    (
        ("stop weather changing", "stop the weather cycle", "disable weather cycle", "turn off weather cycle",
         "keep the weather the same", "atal cylch tywydd", "diffodd cylch tywydd"),
        "doweathercycle", "the weather cycle", "cylch y tywydd",
        "false", "true",
    ),
    (
        ("stop day night cycle", "freeze the day night cycle", "disable daylight cycle", "freeze time",
         "stop time changing", "atal cylch dydd", "rhewi amser"),
        "dodaylightcycle", "the day and night cycle", "cylch dydd a nos",
        "false", "true",
    ),
    (
        ("turn off pvp", "disable pvp", "stop players attacking each other",
         "diffodd pvp", "atal pvp"),
        "pvp", "player-versus-player damage", "difrod chwaraewr yn erbyn chwaraewr",
        "false", "true",
    ),
    (
        ("show coordinates", "turn on coordinates", "enable coordinates",
         "dangos cyfesurynnau", "troi cyfesurynnau ymlaen"),
        "showcoordinates", "the coordinate display", "dangos cyfesurynnau",
        "true", "false",
    ),
)


def _rust_answer(question: str, *, language: str) -> str | None:
    """Return a narrow, source-backed Rust administration answer."""
    is_welsh = language == "cy"
    facepunch_server = "https://wiki.facepunch.com/rust/creating-a-server"
    facepunch_commands = "https://wiki.facepunch.com/rust/useful_commands"
    umod_guide = "https://umod.org/games/rust/guide"
    umod_plugins = "https://umod.org/documentation/plugins/installation"

    if any(term in question for term in (
        "change the time", "changes the time", "change time", "set the time",
        "set time", "time in rust", "rust time", "newid yr amser", "amser",
        "time of day", "make it daytime", "make it night", "freeze time",
        "stop time", "pause time", "day night cycle",
    )):
        if is_welsh:
            return (
                "Yn Rust, defnyddia gonsol y gweinydd neu RCON (mae angen hawliau gweinyddwr):\n\n"
                "`env.time 12` — gosod canol dydd; `env.time 0` — hanner nos.\n\n"
                "I rewi'r cloc: `env.progresstime false`. I'w ailgychwyn: "
                "`env.progresstime true`.\n\n"
                f"Ffynhonnell: {facepunch_commands}"
            )
        return (
            "In Rust, run these in the server console or via RCON (admin permissions required):\n\n"
            "`env.time 12` sets midday; `env.time 0` sets midnight.\n\n"
            "Freeze the clock with `env.progresstime false`; resume it with "
            "`env.progresstime true`.\n\n"
            f"Source: {facepunch_commands}"
        )

    if any(term in question for term in (
        "server cfg", "server config", "configuration file", "config file",
        "where is server cfg", "where do i put rust settings",
    )):
        if is_welsh:
            return (
                "Mae Rust yn darllen `server.cfg` o ffolder `cfg` hunaniaeth y gweinydd: "
                "`rust/server/<server.identity>/cfg/server.cfg` yn y gosodiad safonol. "
                "Gall llwybrau ffeiliau'r Game Panel amrywio; defnyddia wraidd ffeiliau'r gweinydd yn y Game Panel.\n\n"
                "Rho un gosodiad ar bob llinell heb arwydd `+`, er enghraifft:\n\n"
                "`server.hostname \"Fy Ngweinydd\"`\n`server.maxplayers 50`\n\n"
                "Mae `server.cfg` yn cael ei ddarllen wrth gychwyn ac mae'n cymryd blaenoriaeth dros "
                "osodiadau'r llinell orchymyn. Gwna gopi wrth gefn cyn golygu.\n\n"
                f"Ffynhonnell: {facepunch_server}"
            )
        return (
            "Rust reads `server.cfg` from the server identity's `cfg` folder. The standard path is "
            "`rust/server/<server.identity>/cfg/server.cfg`; Game Panel paths can differ, so use "
            "the server's file root in the Panel.\n\n"
            "Put one setting per line without a leading `+`, for example:\n\n"
            "`server.hostname \"My Server\"`\n`server.maxplayers 50`\n\n"
            "Rust reads this file at startup, and it takes priority over command-line settings. "
            "Back it up before editing.\n\n"
            f"Source: {facepunch_server}"
        )

    if any(term in question for term in (
        "server name", "change the name", "change server hostname",
        "server.hostname", "max players", "maximum players", "player limit",
        "server.maxplayers", "world size", "map size", "server.worldsize",
        "map seed", "server.seed",
    )):
        settings = []
        if any(term in question for term in ("server name", "change the name", "change server hostname", "server.hostname")):
            settings.append(("server.hostname \"My Server\"", "en"))
        if any(term in question for term in ("max players", "maximum players", "player limit", "server.maxplayers")):
            settings.append(("server.maxplayers 50", "en"))
        if any(term in question for term in ("world size", "map size", "server.worldsize")):
            settings.append(("server.worldsize 3500", "en"))
        if any(term in question for term in ("map seed", "server.seed")):
            settings.append(("server.seed 12345", "en"))
        lines = "\n".join(f"`{item[0]}`" for item in settings)
        if is_welsh:
            return (
                "Gellir gosod y gwerthoedd hyn yn `server.cfg` (heb arwydd `+`) neu fel newidynnau "
                "cychwyn gyda `+` yn llinell gychwyn y gweinydd. Enghreifftiau — addasa'r gwerthoedd "
                "i'r hyn rwyt ei eisiau:\n\n"
                f"{lines}\n\n"
                "Mae maint y byd a'r hedyn yn effeithio ar gynhyrchu'r map; gwna gopi wrth gefn a "
                "gwiriwch effaith unrhyw newid ar y byd presennol cyn ailgychwyn neu wneud wipe.\n\n"
                f"Ffynhonnell: {facepunch_server}"
            )
        return (
            "These values can go in `server.cfg` (without a leading `+`) or as `+` startup "
            "variables in the server's startup command. Examples — change the values to suit:\n\n"
            f"{lines}\n\n"
            "World size and seed affect map generation. Back up the server and check what a change "
            "means for the existing world before restarting or wiping.\n\n"
            f"Source: {facepunch_server}"
        )

    if any(term in question for term in (
        "query port", "queryport", "server not showing", "not appearing in browser",
        "server browser", "ports does rust use", "rust ports", "open ports",
    )):
        if is_welsh:
            return (
                "Ar gyfer rhestru a chysylltu â gweinydd Rust, mae `server.port` a "
                "`server.queryport` yn defnyddio UDP a rhaid iddynt fod yn borthladdoedd gwahanol. "
                "Os na osodir `server.queryport`, mae Rust yn dewis gwerth diofyn yn seiliedig ar "
                "y porthladdoedd gweinydd/RCON. Mae RCON yn defnyddio TCP.\n\n"
                "Gwiriwch fod y porthladdoedd cyfatebol wedi'u dyrannu a'u caniatáu gan y Panel a'r "
                "wal dân; paid â dyfalu rhifau porthladdoedd ar gyfer dy letywr.\n\n"
                f"Ffynhonnell: {facepunch_server}"
            )
        return (
            "Rust uses UDP for both `server.port` and `server.queryport`; they must be different. "
            "If `server.queryport` is not set, Rust chooses a default based on the server/RCON "
            "ports. RCON uses TCP.\n\n"
            "Check that the matching allocations are present and allowed by your Panel and firewall. "
            "Don't assume port numbers: use the allocations configured by your host.\n\n"
            f"Source: {facepunch_server}"
        )

    if any(term in question for term in (
        "update rust", "rust update", "update my rust server", "rust server update",
        "server update failed",
    )):
        if is_welsh:
            return (
                "Mae gweinydd Rust swyddogol yn cael ei ddiweddaru drwy SteamCMD (App ID `258550`). "
                "Ar weinydd Cymru Hosting Game Panel, defnyddia'r dull diweddaru a ddarperir ar gyfer y gosodiad gweinydd yn "
                "hytrach na mewnosod gorchmynion SteamCMD dy hun yn y cychwyniad. Gwna gopi wrth gefn "
                "o'r byd, ffeiliau a ffurfweddiad yn gyntaf.\n\n"
                "Os wyt yn defnyddio uMod/Oxide, gwiria fod y fersiwn ategol yn cyd-fynd â'r diweddariad "
                "Rust cyn ailagor y gweinydd.\n\n"
                f"Ffynonellau: {facepunch_server} | {umod_guide}"
            )
        return (
            "The official Rust dedicated server is updated through SteamCMD (App ID `258550`). "
            "On a Cymru Hosting Game Panel server, use the update method documented for that game server setup rather than "
            "adding your own SteamCMD commands to the startup line. Back up the world, files and "
            "configuration first.\n\n"
            "If you use uMod/Oxide, check that its build supports the updated Rust version before "
            "bringing the server back online.\n\n"
            f"Sources: {facepunch_server} | {umod_guide}"
        )

    if any(term in question for term in (
        "umod", "oxide", "rust plugin", "plugins not loading", "plugin not loading",
        "install rust plugin", "install plugin",
    )):
        if is_welsh:
            return (
                "Mae uMod/Oxide yn darparu'r haen ategion ar gyfer Rust. Gwiriwch ei fod wedi'i "
                "osod a'i fod yn gydnaws â fersiwn gyfredol y gweinydd; gellir gwirio'r gosodiad "
                "gyda `oxide.version`. Mae ategion Rust fel arfer yn mynd yn y ffolder "
                "`oxide/plugins` (oni bai bod y gwesteiwr wedi newid y llwybr).\n\n"
                "Ar ôl diweddariad gêm, gwiria am ddiweddariad uMod/Oxide a chydnawsedd pob ategyn. "
                "Gwiriwch y logiau dyddiol y gweinydd a'r compiler yn `oxide/logs`; nid yw rhybudd "
                "compiler ar ei ben ei hun yn profi bod ategyn wedi methu llwytho. Gwiriwch y logiau "
                "a'r dibyniaethau cyn penderfynu bod ategyn wedi torri.\n\n"
                "Os oes angen, atodwch hyd at dri ffeil TXT/LOG yn y DM preifat hwn o fewn 10 munud "
                "i fy ateb. Cuddiwch gyfrineiriau, allweddi API a thocynnau cyn rhannu.\n\n"
                f"Ffynonellau: {umod_guide} | {umod_plugins}"
            )
        return (
            "uMod/Oxide provides the plugin layer for Rust. Check that it is installed and supports "
            "the server's current Rust build; `oxide.version` is a documented installation check. "
            "Rust plugin files normally go in `oxide/plugins`, unless the host has changed the path.\n\n"
            "After a game update, check for a matching uMod/Oxide update and plugin compatibility. "
            "Check the daily server and compiler logs under `oxide/logs`; a compiler warning by itself "
            "does not prove that a plugin failed to load. Don't assume a plugin is broken until you have "
            "checked its logs and dependencies.\n\n"
            "If needed, attach up to three TXT/LOG files in this private DM within 10 minutes of my reply. "
            "Redact passwords, API keys and tokens before sharing.\n\n"
            f"Sources: {umod_guide} | {umod_plugins}"
        )

    if any(term in question for term in (
        "rust server wont start", "rust server won t start", "rust server will not start", "rust server won't start",
        "rust wont start", "rust won t start", "rust won't start", "rust will not start",
        "rust startup failed", "rust server startup failed", "rust server stuck starting",
        "rust server keeps crashing on startup", "rust crash on startup",
        "rust server crashes when starting", "rust server not booting", "nid yw fy ngweinydd rust yn cychwyn", "gweinydd rust ddim yn cychwyn",
    )):
        if is_welsh:
            return (
                "Paid â wipeio'r map nac ailosod y gweinydd eto. Gall cychwyn Rust gymryd sawl munud; "
                "edrych yn y consol y Game Panel am `Server startup complete`. Os nad yw'n cyrraedd yno, "
                "mae angen gweld y gwall cyntaf, nid dyfalu'r achos.\n\n"
                "Anfon y darn bach o'r consol o amgylch y `Error` neu `Exception` cyntaf (tua 20–30 llinell "
                "cyn ac ar ôl), ynghyd â'r llinellau cychwyn perthnasol. Os yw'n weinydd uMod/Oxide, "
                "gall y logiau dyddiol yn `oxide/logs` helpu hefyd. Gallwch atodi ffeil TXT neu LOG yn "
                "y DM preifat hwn o fewn 10 munud.\n\n"
                "Cuddia unrhyw gyfrinair RCON, API key neu docyn cyn ei rannu. Peidiwch â dileu "
                "ffeiliau `.sav`, `.map` na data chwaraewyr.\n\n"
                f"Ffynonellau: {facepunch_server} | https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting | https://umod.org/documentation/logs"
            )
        return (
            "Don't wipe the map or reinstall the server yet. Rust can take several minutes to start; "
            "check the Game Panel console for `Server startup complete`. If it never appears, we need "
            "the first useful error rather than guessing the cause.\n\n"
            "Send the small console excerpt around the first `Error` or `Exception` (about 20–30 lines "
            "before and after), plus the relevant startup lines. If this is a uMod/Oxide server, its "
            "daily logs under `oxide/logs` may help too. You can attach a TXT or LOG file in this "
            "private DM within 10 minutes.\n\n"
            "Redact any RCON password, API key or token before sharing. Don't delete `.sav`, `.map` "
            "or player data files.\n\n"
            f"Sources: {facepunch_server} | https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting | https://umod.org/documentation/logs"
        )

    if any(term in question for term in (
        "rust server freezes while loading map", "rust server frozen loading map",
        "rust server stuck loading map", "rust map loading freeze",
        "rust server freezes on map load",
    )):
        if is_welsh:
            return (
                "Os yw gweinydd Rust yn rhewi wrth lwytho map personol, mae un achos hysbys yn ymwneud "
                "â map heb ardal gefnfor addas ar gyfer llwybrau Cargo Ship; gall map sydd bron i gyd yn "
                "ddŵr achosi problemau hefyd. Nid yw hyn yn profi mai dyna'r broblem ar dy weinydd.\n\n"
                "Cadarnha mai map personol sy'n cael ei ddefnyddio, anfon ei enw/ffynhonnell a'r darn log "
                "o amgylch y rhewi. Paid â dileu'r map na newid gosodiadau Cargo Ship cyn gwirio'r dystiolaeth.\n\n"
                f"Ffynhonnell: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting"
            )
        return (
            "If a Rust server freezes while loading a custom map, one documented cause is a map without "
            "suitable surrounding ocean area for Cargo Ship path generation; an almost-all-water map can "
            "also cause problems. That does not prove this is the cause on your server.\n\n"
            "Confirm whether a custom map is in use, then share its name/source and the log excerpt around "
            "the freeze. Don't delete the map or change Cargo Ship settings until the evidence supports it.\n\n"
            "Source: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting"
        )

    if any(term in question for term in (
        "rust nullreferenceexception on startup", "rust server nullreferenceexception",
        "rust nre on startup", "rust server nre", "rust null reference on startup",
    )):
        if is_welsh:
            return (
                "Nid yw NullReferenceException ar y consol yn nodi'r achos ar ei ben ei hun. Mae "
                "dogfennaeth Facepunch yn nodi y gall map personol â prefab diffygiol achosi NRE wrth "
                "gychwyn, a bod angen y log gweinydd llawn i weld manylion y gwall.\n\n"
                "Anfon y darn log llawn o amgylch yr NRE (gan gynnwys stack trace os yw ar gael), "
                "a dweud a yw map personol neu ategion wedi'u defnyddio. Paid â dileu ffeiliau map/save.\n\n"
                f"Ffynhonnell: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting"
            )
        return (
            "A NullReferenceException in the console does not identify the cause by itself. Facepunch "
            "notes that a broken prefab in a custom map can cause an NRE during startup, and that the "
            "full server log is needed for the detailed error.\n\n"
            "Send the full log excerpt around the NRE (including its stack trace if present), and say "
            "whether a custom map or plugins are in use. Don't delete map or save files.\n\n"
            "Source: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting"
        )

    if any(term in question for term in (
        "rust couldnt download map", "rust couldn t download map", "rust could not download map",
        "rust couldn't download map", "rust map download failed",
        "rust errors downloading map", "rust server map url",
    )):
        if is_welsh:
            return (
                "Os na all gweinydd Rust lawrlwytho map personol, gwiria fod URL y map yn ddolen "
                "lawrlwytho uniongyrchol gyhoeddus, heb dudalen mewngofnodi na dolen rhannu ffeil. "
                "Gwiriwch hefyd nad oes camgymeriad teipio a bod y safle'n hygyrch.\n\n"
                "Anfon y neges gwall a'r URL (heb unrhyw docyn preifat). Paid â newid y byd neu "
                "ddileu ffeiliau presennol cyn cadarnhau'r URL.\n\n"
                f"Ffynhonnell: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting"
            )
        return (
            "If a Rust server cannot download a custom map, check that its map URL is a publicly "
            "accessible direct-download link, not a login page or file-sharing page. Also check for "
            "typos and confirm the hosting site is reachable.\n\n"
            "Share the exact error and the URL (with any private tokens removed). Don't reset the world "
            "or delete existing files before the URL has been checked.\n\n"
            "Source: https://wiki.facepunch.com/rust/FAQ_and_Troubleshooting"
        )

    if any(term in question for term in (
        "rust plugin not loading", "rust plugins not loading", "rust plugin wont load", "rust plugin won t load",
        "rust plugin won't load", "rust plugin will not load", "oxide plugin not loading",
        "oxide plugins not loading", "rust plugin compile error", "oxide compile error",
        "rust plugin error", "oxide plugin error", "ategyn rust ddim yn llwytho", "ategyn rust yn methu llwytho",
    )):
        if is_welsh:
            return (
                "Ar gyfer ategyn Rust nad yw'n llwytho, gwiria'r pethau hyn cyn ei ailosod:\n\n"
                "1. Rhedeg `oxide.version` yn y consol i gadarnhau bod Oxide/uMod wedi llwytho. "
                "Mae angen Oxide 2.0 neu uwch ar ategion Oxide.\n"
                "2. Gwiria fod y ffeil ategyn yn y ffolder `oxide/plugins` ac nad yw ei henw na'i "
                "estyniad `.cs` wedi newid.\n"
                "3. Edrych yn `oxide/logs` am log y gweinydd a'r compiler. Nid yw rhybudd compiler "
                "ar ei ben ei hun o reidrwydd yn golygu bod yr ategyn wedi methu.\n\n"
                "Anfon enw/fersiwn yr ategyn a'r darn log sy'n dangos y gwall compile/load. Gellir "
                "atodi hyd at dri ffeil TXT/LOG yn y DM preifat hwn o fewn 10 munud. Cuddia "
                "gyfrineiriau, API keys a thocynnau. Peidiwch â newid gosodiadau nes bod y gwall "
                "wedi'i nodi.\n\n"
                f"Ffynonellau: https://umod.org/documentation/plugins/installation | https://umod.org/documentation/logs"
            )
        return (
            "For a Rust plugin that won't load, check these before reinstalling it:\n\n"
            "1. Run `oxide.version` in the server console to confirm Oxide/uMod loaded. Oxide "
            "plugins require Oxide 2.0 or higher.\n"
            "2. Check that the plugin file is in `oxide/plugins` and that its filename and `.cs` "
            "extension have not been changed.\n"
            "3. Inspect `oxide/logs` for the daily server and compiler logs. A compiler warning "
            "alone does not necessarily mean the plugin failed.\n\n"
            "Send the plugin name/version and the log excerpt showing the compile/load error. "
            "You can attach up to three TXT/LOG files in this private DM within 10 minutes. "
            "Redact passwords, API keys and tokens. Don't change settings until we have identified "
            "the actual error.\n\n"
            f"Sources: https://umod.org/documentation/plugins/installation | https://umod.org/documentation/logs"
        )

    if any(term in question for term in (
        "find command", "find console", "search rust commands", "search for rust console commands", "unknown rust command",
        "what command", "console command list",
    )):
        if is_welsh:
            return (
                "Yn y consol gweinydd Rust, defnyddia `find <term>` i chwilio am orchmynion a "
                "newidynnau sy'n cyfateb. Mae'r canlyniadau'n dibynnu ar fersiwn y gweinydd a'r "
                "ategion sydd wedi'u gosod. Mae angen hawliau gweinyddwr ar rai gorchmynion.\n\n"
                f"Ffynhonnell: {facepunch_commands}"
            )
        return (
            "In the Rust server console, use `find <term>` to search matching commands and "
            "variables. Results depend on the server build and installed plugins. Some commands "
            "require administrator permissions.\n\n"
            f"Source: {facepunch_commands}"
        )

    return None


def lookup_game_answer(message: str, *, language: str = "en") -> str | None:
    """Return a sourced answer for a known, high-confidence game FAQ."""
    question = _normalise(message)
    if not question:
        return None

    if "rust" in question:
        rust_answer = _rust_answer(question, language=language)
        if rust_answer is not None:
            return rust_answer

    if not any(term in question for term in ("minecraft", "bedrock")):
        return None
    for phrases, rule, effect, effect_cy, value, opposite in _BEDROCK_RULES:
        if any(_normalise(phrase) in question for phrase in phrases):
            if language == "cy":
                return (
                    f"Yn Minecraft Bedrock, defnyddia'r gamerule hwn i newid {effect_cy}:\n\n"
                    f"`/gamerule {rule} {value}`\n\n"
                    f"I wrthdroi'r newid, defnyddia `/gamerule {rule} {opposite}`.\n\n"
                )
            return (
                f"In Minecraft Bedrock, use this gamerule to change {effect}:\n\n"
                f"`/gamerule {rule} {value}`\n\n"
                f"To reverse it, use `/gamerule {rule} {opposite}`.\n\n"
            )
