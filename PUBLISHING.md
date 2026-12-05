# Publishing Storage Scout on GitHub

Everything is ready locally. Nothing is public until you do the steps below.

## 0. Check what will be public
`.gitignore` keeps these out of the repo: `dist\` (the .exe goes on Releases instead), the
class .docx files, `DEMO-NOTES.md` and the old `screenshots\` folder.
`CLAUDE.md` *is* included (it's the project's rules); remove it first if you'd rather not share it.
The website screenshots in `docs\img` were taken with **Hide file names** on, or use the
Practice run sample files.

## 1. Set your git name (once per PC)
Use any name you're happy to show publicly. For the email, GitHub gives you a private one:
github.com > Settings > Emails > tick "Keep my email addresses private", then copy the
`...@users.noreply.github.com` address.

    git config --global user.name "Your Name"
    git config --global user.email "12345678+yourname@users.noreply.github.com"

## 2. Make the first commit
In this folder (`P3`):

    git add -A
    git status
    git commit -m "Storage Scout 1.0"

Check the `git status` list before committing: no .docx, no dist, no personal files.

## 3. Create the repo on GitHub
github.com > **New repository** > name it `storage-scout` > Public > do **not** add a README,
.gitignore or license (you already have them) > Create. Then run the two lines GitHub shows under
"push an existing repository", which look like:

    git remote add origin https://github.com/YOURNAME/storage-scout.git
    git push -u origin main

(If git says the branch is `master`, run `git branch -M main` first.)

## 4. Turn on the website
Repo > **Settings > Pages** > Source: "Deploy from a branch" > Branch: `main`, folder `/docs` >
Save. After a minute or two the site is at `https://YOURNAME.github.io/storage-scout/`.
The Download and "Report a problem" buttons work out the repo address by themselves.

## 5. Upload the app (Release)
1. Rebuild if you changed code: `tools\build.bat` (makes `dist\StorageScout.zip`).
2. Repo > **Releases > Draft a new release** > Choose a tag: type `v1.0` > Create new tag.
3. Title `Storage Scout 1.0`. Drag `dist\StorageScout.zip` into the box.
   Keep the file name exactly `StorageScout.zip`: the website's Download button links to it.
4. **Publish release**.

Test it: open the website, click Download, and run the exe.

## 6. Bug reports
Issues are on by default. The "Something went wrong" form (in `.github\ISSUE_TEMPLATE`) asks for
the Windows version and steps, and reminds people not to paste file names.

## Later updates
Change code > `tools\build.bat` > `git add -A`, `git commit -m "what changed"`, `git push` >
new Release (`v1.1`) with the new `StorageScout.zip`. Also bump the version in
`tools\version_info.txt`.

## Selling Plus (when you're ready)
Right now Plus only accepts test keys (`tools/test_keys.txt`). To sell real keys:
1. Make a Lemon Squeezy account (you must do this yourself; you may need to be 18+). Create a product
   "Storage Scout Plus" with two variants, e.g. $1/month and $8/year, and turn on **License keys**
   (activation limit 3 is a good default). Lemon Squeezy handles payments and sales tax and emails
   the key to the buyer.
2. Copy the product's checkout link into `STORE_URL` in `scout/plus.py` (and adjust `PRICE_TEXT`).
3. Rebuild (`toolsuild.bat`) and publish a new Release. From then on test keys stop working, and
   bought keys are checked with Lemon Squeezy's license API (only the key is sent).
4. On the website, change "Coming soon" in the Plus section to a link to the same checkout page.
Check with your school before selling a class project, and code-sign the exe once people pay.

## Ending the Organize beta
Organize is free for everyone while it's in beta. To make it Plus-only, remove `"organize"` from
`BETA_FREE` in `scout/plus.py`, rebuild and publish a new Release. People keep their Undo either way.
On the website, change the "Free beta" tag in the Plus section.

## License
`LICENSE` is the MIT license: anyone can use, change and share the code, with no warranty.
Replace "the Storage Scout author" with your name if you want credit.
