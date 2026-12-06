from apps.organizations.permissions import register

VIEW_PROJECT = "projects.view_project"  # organization-wide projects; private ones need membership
MANAGE_PROJECT = "projects.manage_project"  # create/edit any project, members, and every task
LOG_TIME = "projects.log_time"  # log own time on tasks of projects you are a member of
VIEW_ALL_TIME = "projects.view_all_time"  # see everyone's time entries, not only your own

register(
    "projects",
    {
        VIEW_PROJECT: "View projects (private projects only when a member)",
        MANAGE_PROJECT: "Create and edit projects, manage members and all tasks",
        LOG_TIME: "Log your own time on project tasks",
        VIEW_ALL_TIME: "View everyone's time entries",
    },
)
