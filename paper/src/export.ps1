$w = New-Object -ComObject Word.Application; $w.Visible = $false
$doc = $w.Documents.Open("C:\Users\Asus\Desktop\ESD\report\ieee\esd_45_24_40_ieee.docx"); $doc.Repaginate(); "Pages: " + $doc.ComputeStatistics(2)
$doc.ExportAsFixedFormat("C:\Users\Asus\Desktop\ESD\report\ieee\esd_45_24_40_ieee.pdf", 17); $doc.Close(0); $w.Quit()
