# Custom Game Server Installation Definitions

## Purpose

Orinoco can prepare a custom game server installation definition when the official catalogue does not contain a suitable starting point. This is an administrator-controlled authoring and review workflow. It does not install software or change the Cymru Hosting Game Panel.

## Administrator workflow

1. Open **Game Server Definitions** in the administrator workspace.
2. Check the cached catalogue first. Refresh it if its status is stale or it has not yet been checked.
3. If no suitable definition exists, open **Create a custom game server definition**.
4. Insert the starter template and edit the JSON for the intended game and server runtime.
5. Validate and save the draft. Orinoco applies the same structural validation used for downloaded catalogue definitions.
6. Review the saved snapshot and its SHA-256 checksum.
7. Export the exact saved JSON only after reviewing the installation script, startup command, container images, environment variables and configuration.

The current authoring interface is a JSON template/editor. It does not yet generate installation scripts from documentation or run an AI-generated script. Administrators must supply and review the content.

## Required definition fields

- `name`, `author` and `startup`.
- `config` maps for files, startup detection and logs; an optional stop command may also be supplied.
- `scripts.installation` with a script string, container image and optional entrypoint.
- A Docker image map or a single image, as supported by the definition format.
- Optional variables, features and file deny-list entries, subject to validation limits.

The author must be a valid email address. Variable environment names must be unique, uppercase and must not use reserved server variables. The validator applies bounds to the document, scripts, strings, variables and image entries.

## Storage and provenance

Custom definitions receive a local `custom-` identifier and are stored in the existing versioned definition store. Orinoco calculates a SHA-256 checksum over the canonical validated JSON and records the creation time. The list view returns metadata only; the full script body is shown only when an administrator reviews or exports the saved version.

## Safety boundary

- Definition content is data. Orinoco does not execute installation scripts, startup commands, binaries or downloaded repository code.
- Saving a draft does not import it into the Game Panel.
- Export is an explicit administrator action. Import must be performed manually after review using the Game Panel's supported workflow.
- The catalogue comparison is read-only and uses low-confidence name hints only. A name match is not proof that two definitions are identical.
- No existing definition is overwritten and no customer server is updated, reinstalled or modified.
- Review the source, author, script, container image, variables and local customisations before any manual import.

## Future enhancement

A later phase can add evidence-backed authoring assistance that researches approved documentation, proposes a draft and explains the source for each suggested setting. Any such proposal must remain a draft, pass the same validator and require administrator review before export. It must never execute or automatically import generated content.
