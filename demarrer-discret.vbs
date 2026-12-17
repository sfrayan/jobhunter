' Demarre Job Hunter en arriere-plan, sans fenetre noire.
' Avec l'argument "ouvrir" : ouvre aussi le navigateur. S'il tourne deja, il n'est pas lance une 2e fois.
Option Explicit
Dim sh, fso, dossier, adresse, i
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
dossier = fso.GetParentFolderName(WScript.ScriptFullName)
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
adresse = "http://127.0.0.1:" & PortJobHunter()

Function Repond()
  On Error Resume Next
  Dim h
  Set h = CreateObject("MSXML2.ServerXMLHTTP.6.0")
  h.setTimeouts 1000, 1000, 3000, 3000
  h.open "GET", adresse & "/", False
  h.send
  Repond = (Err.Number = 0)
  If Repond Then Repond = (h.status > 0)
End Function

If Not Repond() Then
  sh.Run "cmd /c """ & dossier & "\lancer-fond.cmd""", 0, False
  For i = 1 To 90
    WScript.Sleep 1000
    If Repond() Then Exit For
  Next
  If Not Repond() Then
    If WScript.Arguments.Count > 0 Then MsgBox "Job Hunter ne repond pas. Le journal est ici :" & vbCrLf & sh.ExpandEnvironmentStrings("%USERPROFILE%") & "\.jobhunter\journal.txt", 48, "Job Hunter"
    WScript.Quit 1
  End If
End If
If WScript.Arguments.Count > 0 Then sh.Run adresse
