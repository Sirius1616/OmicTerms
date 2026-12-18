import { createFileRoute, Outlet, redirect } from "@tanstack/react-router"

import { Breadcrumbs } from "@/components/Common/Breadcrumbs"
import { DevFixtureBadge } from "@/components/Common/DevFixtureBadge"
import { Footer } from "@/components/Common/Footer"
import { GlobalSearch } from "@/components/Common/GlobalSearch"
import { NotificationsBell } from "@/components/Common/NotificationsBell"
import { LandingPage } from "@/components/Landing/LandingPage"
import AppSidebar from "@/components/Sidebar/AppSidebar"
import {
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { isLoggedIn } from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout")({
  component: Layout,
  beforeLoad: async ({ location }) => {
    // The root path is public: unauthenticated visitors see the landing
    // page there, authenticated users see the dashboard. Every other
    // route in this layout stays protected and redirects to login.
    if (!isLoggedIn() && location.pathname !== "/") {
      throw redirect({
        to: "/login",
      })
    }
  },
})

function Layout() {
  if (!isLoggedIn()) {
    return <LandingPage />
  }

  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset>
        <header className="sticky top-0 z-10 flex h-16 shrink-0 items-center gap-2 border-b bg-background/80 px-4 backdrop-blur">
          <SidebarTrigger className="-ml-1 text-muted-foreground" />
          <Breadcrumbs className="hidden md:block" />
          <div className="ml-auto flex items-center gap-1">
            <GlobalSearch />
            <NotificationsBell />
          </div>
        </header>
        <main className="flex-1 p-6 md:p-8">
          <div className="mx-auto max-w-[1600px]">
            <Outlet />
          </div>
        </main>
        <Footer />
      </SidebarInset>
      <DevFixtureBadge />
    </SidebarProvider>
  )
}
