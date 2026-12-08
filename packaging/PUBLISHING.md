# Publishing Orbit Link to the package repositories

Everything is automated by `.github/workflows/release.yml`. Pushing a tag like `v0.1.0` tests, builds every package, makes the GitHub release, and publishes to COPR, the AUR and the PPA. You set it up once with the accounts below; after that a release is one `git tag` + `git push`.

Each publishing step is skipped (not failed) until its secret exists, so you can set them up one at a time.

## 0. Keys that already exist

`~/orbit-release-keys/` (outside the repo, private):

| File | What it is |
|---|---|
| `orbit-link-release.jks` | The Android signing key. Every future APK must be signed with it, or phones can't update. **Back up this folder somewhere safe and offline** (USB stick, password manager). |
| `android-keystore-password.txt` | Its password |
| `orbit-link-release.jks.b64` | The same key as text, for the GitHub secret |
| `aur_ed25519`, `aur_ed25519.pub` | The SSH key the release pipeline uses to update the AUR package |

The key's SHA-256 fingerprint is `90:5F:5F:F1:44:E4:99:27:DC:A7:2A:58:7B:13:35:4C:44:3E:0E:C2:91:5C:1E:5D:A6:3C:35:B9:55:DB:B0:FD`. F-Droid and IzzyOnDroid ask for it.

## 1. GitHub secrets (Settings → Secrets and variables → Actions)

| Secret | Value |
|---|---|
| `ANDROID_KEYSTORE_B64` | Contents of `orbit-link-release.jks.b64` |
| `ANDROID_KEYSTORE_PASSWORD` | Contents of `android-keystore-password.txt` |
| `ANDROID_KEY_ALIAS` | `orbit-link` |
| `COPR_CONFIG` | See step 2 |
| `AUR_SSH_KEY` | Contents of `aur_ed25519` (the private one) |
| `PPA_GPG_KEY` | See step 4 |

Variable (same page, "Variables" tab): `PPA_SERIES` = the Ubuntu releases to build for, space-separated codenames, e.g. `noble` plus every newer release Ubuntu still supports.

## 2. Fedora: COPR (gives `sudo dnf copr enable sbferdous/orbit-link`)

1. Create a Fedora account: https://accounts.fedoraproject.org (username `sbferdous` if free; otherwise change `COPR=` in `install.sh` and `sbferdous/orbit-link` in the workflow).
2. Log in at https://copr.fedorainfracloud.org → New project:
   - name `orbit-link`;
   - chroots: every current `fedora-*-x86_64` plus `fedora-rawhide-x86_64` (the package is noarch; one chroot per Fedora release is enough);
   - leave "Follow Fedora branching" on.
3. Go to https://copr.fedorainfracloud.org/api, copy the config block shown there, and paste the whole block as the `COPR_CONFIG` secret. The token expires after about 6 months; renew it there.

## 3. Arch: AUR (gives `yay -S orbit-link`)

1. Create an account at https://aur.archlinux.org/register.
2. My Account → SSH Public Key: paste the contents of `aur_ed25519.pub`.
3. That's all. The first release creates the `orbit-link` package.

## 4. Ubuntu: Launchpad PPA (gives `sudo add-apt-repository ppa:sbferdous/orbit-link`)

1. Create a Launchpad account: https://launchpad.net (name `sbferdous` if free; otherwise change `PPA=` in `install.sh` and `ppa:sbferdous/orbit-link` in the workflow).
2. Launchpad signs uploads with a GPG key tied to **an email on your Launchpad account**. Make one in a separate keyring, so your own keys aren't touched:
   ```
   export GNUPGHOME=~/orbit-release-keys/gnupg && mkdir -m 700 -p $GNUPGHOME
   gpg --quick-gen-key "Orbit Link release <YOUR-LAUNCHPAD-EMAIL>" rsa4096 sign never
   gpg --keyserver keyserver.ubuntu.com --send-keys $(gpg --list-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')
   gpg --armor --export-secret-keys > ~/orbit-release-keys/ppa-key.asc
   ```
   (Leave the passphrase empty when asked; the CI can't type one. Then the key is protected only by GitHub's secret storage.)
3. Launchpad → your profile → OpenPGP keys: paste the fingerprint. Launchpad emails you an encrypted message; decrypt it with `GNUPGHOME=~/orbit-release-keys/gnupg gpg -d` and open the link.
4. Your profile → Create a new PPA: name `orbit-link`, display name "Orbit Link".
5. Secret `PPA_GPG_KEY` = contents of `ppa-key.asc`; variable `PPA_SERIES` as above.

Debian itself (not Ubuntu) gets the `.deb` from the GitHub release through `install.sh`; it has no PPA.

## 5. Make a release

```
# bump VERSION in the Makefile, Version in packaging/rpm/orbit-link.spec, pkgver in packaging/arch/PKGBUILD,
# versionName/versionCode in android/app/build.gradle.kts, a <release> in the metainfo, and packaging/debian/changelog
git tag v0.1.0 && git push origin v0.1.0
```
Then watch the Actions tab. The GitHub release gets the APK, the rpm/deb/Arch packages, `install.sh` and `SHA256SUMS`.

## 6. Android stores (after the first release)

- **IzzyOnDroid**: open a request at https://gitlab.com/IzzyOnDroid/repo/-/issues with the GitHub repo link and the key fingerprint above. It picks up new GitHub releases by itself.
- **Obtainium**: nothing to do. Users add the GitHub repo URL.
- **F-Droid**: the app no longer uses Google services, so it qualifies. Open a request at https://gitlab.com/fdroid/rfp/-/issues after the first release.

## Not yet automated

- **Flathub:** needs a Flatpak manifest and the sandbox work (portals for input, keep-awake and notifications).
- **Windows** (winget / Microsoft Store): needs the Windows backend and a Windows build. That's the next big piece of work.
