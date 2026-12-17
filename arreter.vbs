' Arrete Job Hunter (le programme qui ecoute le port de Job Hunter sur ce PC), sans fenetre noire.
Option Explicit
Dim sh, fso
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Function PortJobHunter()
  ' JOBHUNTER_PORT de reglages.env s'il est donne, sinon 8000
  Dim f, chemin, ligne
  PortJobHunter = "8000"
  chemin = CreateObject("WScript.Shell").ExpandEnvironmentStrings("%USERPROFILE%") & "\.jobhunter\reglages.env"
  If Not fso.FileExists(chemin) Then Exit Function
  Set f = fso.OpenTextFile(chemin, 1)
  Do Until f.AtEndOfStream
    ligne = Replace(Trim(f.ReadLine), " ", "")
    If Left(ligne, 15) = "JOBHUNTER_PORT=" Then PortJobHunter = Mid(ligne, 16)
  Loop
  f.Close
End Function
sh.Run "powershell -NoProfile -Command ""Get-NetTCPConnection -LocalPort " & PortJobHunter() & " -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }""", 0, True
MsgBox "Job Hunter est arrete. Double-cliquez sur le raccourci Job Hunter pour le rallumer.", 64, "Job Hunter"
