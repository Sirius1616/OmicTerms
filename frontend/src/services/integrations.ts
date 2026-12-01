import type {
  CompatibilityReportsPublic,
  FormatsPublic,
  ProjectTreePublic,
  ToolsPublic,
} from "@/client"
import {
  CompatibilityService,
  ProjectsService,
  RegistryService,
} from "@/client"

export const COMPATIBILITY_RULES_DOC_URL =
  "https://github.com/Sirius1616/OmicTerms/blob/main/docs/compatibility-rules.md"

export const registryApi = {
  async listTools(): Promise<ToolsPublic> {
    return RegistryService.listTools()
  },

  async listFormats(): Promise<FormatsPublic> {
    return RegistryService.listFormats()
  },
}

export const compatibilityApi = {
  async listProjectsTree(): Promise<ProjectTreePublic> {
    return ProjectsService.readProjectsTree()
  },

  async runCheck(
    experimentId: string,
    targets: string[],
    intendedUse?: string,
  ): Promise<CompatibilityReportsPublic> {
    return CompatibilityService.readCompatibility({
      experimentId,
      targets: targets.join(","),
      intendedUse,
    })
  },
}
