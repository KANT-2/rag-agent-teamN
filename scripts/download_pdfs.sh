#!/usr/bin/env bash
# Brother 공식 한국어 매뉴얼 PDF 2종 다운로드
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/pdfs
curl -fSL -o data/pdfs/inkjet_dcpt830dw.pdf https://support.brother.com/g/s/id/htmldoc/mfc/cv_dcpt830dw/kor/PDF/PDF.pdf
curl -fSL -o data/pdfs/laser_dcpl2508dw.pdf https://support.brother.com/g/s/id/htmldoc/mfc/cv_dcpl2508dw/kor/PDF/PDF.pdf
sha256sum data/pdfs/*.pdf
