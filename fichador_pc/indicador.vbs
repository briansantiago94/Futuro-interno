Set shell = CreateObject("WScript.Shell")
Set env = shell.Environment("PROCESS")
script = env("ProgramData") & "\FuturoFichador\app\indicador.ps1"
command = "powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & script & """"
Do
  result = shell.Run(command, 0, True)
  If result = 2 Then WScript.Quit
  WScript.Sleep 10000
Loop
