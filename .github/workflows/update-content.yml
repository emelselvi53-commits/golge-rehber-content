name: Update content

on:
  schedule:
    - cron: "23 5 * * 1"   # her pazartesi 05:23 UTC (08:23 Türkiye saati)
  workflow_dispatch:        # Actions sekmesinden elle de çalıştırılabilir

permissions:
  contents: write
  pull-requests: write

jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Yeni kelimeleri bul ve cevir
        run: python scripts/update_content.py

      - name: Degisiklik varsa Pull Request ac
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          if [ -z "$(git status --porcelain content.json)" ]; then
            echo "Yeni kelime yok, PR acilmadi."
            exit 0
          fi
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git checkout -B auto/new-words
          git add content.json
          git commit -m "content: add new words"
          git push --force origin auto/new-words
          if [ -z "$(gh pr list --head auto/new-words --state open --json number --jq '.[].number')" ]; then
            gh pr create --base main --head auto/new-words \
              --title "content: new words (needs review)" \
              --body "Otomatik bulunan yeni kelimeler. Files changed sekmesinde eklenen satirlari oku. Yanlis ceviri varsa o satiri duzelt ya da sil, sonra Merge et."
          else
            echo "Acik bir PR zaten var, guncellendi."
          fi
