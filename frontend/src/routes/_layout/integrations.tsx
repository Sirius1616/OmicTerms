import { createFileRoute } from "@tanstack/react-router"
import { PageHeader } from "@/components/Common/PageHeader"
import CompatibilityTab from "@/components/Integrations/CompatibilityTab"
import ImportTab from "@/components/Integrations/ImportTab"
import RegistryTab from "@/components/Integrations/RegistryTab"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"

export const Route = createFileRoute("/_layout/integrations")({
  component: Integrations,
  head: () => ({ meta: [{ title: "Integrations - OmicTerms" }] }),
})

function Integrations() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Integrations"
        description="What the platform supports today, what is planned, and whether your datasets can be compared — checked deterministically before you commit to an analysis."
      />
      <Tabs defaultValue="registry">
        <TabsList>
          <TabsTrigger value="registry" data-testid="integrations-tab-registry">
            Tools &amp; formats
          </TabsTrigger>
          <TabsTrigger
            value="compatibility"
            data-testid="integrations-tab-compatibility"
          >
            Compatibility
          </TabsTrigger>
          <TabsTrigger value="import" data-testid="integrations-tab-import">
            Import
          </TabsTrigger>
        </TabsList>
        <TabsContent value="registry">
          <RegistryTab />
        </TabsContent>
        <TabsContent value="compatibility">
          <CompatibilityTab />
        </TabsContent>
        <TabsContent value="import">
          <ImportTab />
        </TabsContent>
      </Tabs>
    </div>
  )
}
