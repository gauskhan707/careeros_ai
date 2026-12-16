# CareerOS AI

A private, single-user career dashboard for searching public job feeds, reviewing eligibility and preparing applications. Runs on your own computer without Codex. Public searches need internet access. Profile editing, stored jobs, matching and document preparation work locally. No paid service or third-party login is required.

## Start on Windows

Install Python 3.12 with the Windows `py` launcher, Node 24 LTS and npm. From this repository in a regular PowerShell window run

```powershell
.\scripts\start_windows.ps1
```

The first run creates the virtual environment if needed, installs locked frontend packages and pinned Python dependencies, builds the UI and migrates the database. Open [CareerOS AI](http://127.0.0.1:8000). Leave the window running. Ctrl+C stops the server and scheduler. No environment file is needed for local use. Keep `data/` and any exported files private. See [operations](docs/OPERATIONS.md) before upgrading an existing database or enabling scheduling.

## First session

1. Open **Career Profile**, upload a PDF, DOCX, TXT or Markdown résumé up to 10 MB and check each proposed fact. Enter the countries where you can work, dates, verified employment months, target roles, modes, salary units and notice period. Keep projects, education and internships separate. GitHub preview reads public repositories only when requested. Confirm each project before adding it. Use **Confirm & Save Profile** to make evidence available to matching.
2. For a trial, load the clearly labeled synthetic six-month sample in an empty profile. Delete the sample before using your own details. The sample is not a statement about your experience.
3. Go to **Sources & Discovery** and choose **Run Live Discovery Now**. Check coverage warnings. Review proposed employer boards individually. For restricted portals, paste a job description that you are permitted to use together with its link.
4. Open **Opportunity Feed**. The default target filter emphasizes your role families. Clear it to inspect adjacent roles. Review a posting, source dates, location restrictions, qualification gaps and evidence. Confirm availability with the employer. Shortlist individually or in a batch.
5. In **Applications & Approvals**, prepare the package, inspect each file, compare the résumé, review answers and download the exports. Saving profile corrections requires regenerating the package. Request an approval, approve and execute a **dry run** to rehearse. Nothing is sent. To actually apply, use the employer portal yourself and record a receipt only after submitting there.
6. In **Interviews & Comms**, prepare an interview, log a reply or rehearse a draft. In **Security & Ops**, set daily times, review budget usage, manage alerts and export a private profile backup. Scheduling is off by default.

## Evidence and limits

Read the [independent audit](docs/INDEPENDENT_AUDIT.md), [acceptance results](docs/ACCEPTANCE.md), [provider comparison](docs/PROVIDER_AUDIT.md), [architecture](docs/ARCHITECTURE.md), [development tools](docs/TOOLING.md), [security](docs/SECURITY.md) and [operating guide](docs/OPERATIONS.md). [STATUS.md](STATUS.md) tracks the last verification. There is no autonomous external application, recruiter send, paid model use or deployed cloud worker.
