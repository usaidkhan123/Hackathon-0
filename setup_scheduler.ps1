$action = New-ScheduledTaskAction `
    -Execute 'C:\Users\User\Desktop\hackathon 0\venv\Scripts\python.exe' `
    -Argument '"C:\Users\User\Desktop\hackathon 0\orchestrator.py" --scheduled' `
    -WorkingDirectory 'C:\Users\User\Desktop\hackathon 0'

$trigger = New-ScheduledTaskTrigger -Daily -At '5:00PM'

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries

Register-ScheduledTask `
    -TaskName 'AI_Employee_Orchestrator' `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description 'AI Employee - Posts approved social media content daily at 5 PM' `
    -Force

Write-Host "Task created successfully!"
Write-Host ""
Get-ScheduledTask -TaskName 'AI_Employee_Orchestrator' | Format-List TaskName, State, Description
