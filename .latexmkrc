$pdf_mode = 5;  # xelatex
$xelatex = 'xelatex -synctex=1 -interaction=nonstopmode -file-line-error %O %S';
$biber = 'biber %O %S';
# 模板原设 $out_dir = 'build'；为便于 TeXstudio 直接预览，PDF 改为输出在本目录
