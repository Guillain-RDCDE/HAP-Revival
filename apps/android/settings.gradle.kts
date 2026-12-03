pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "HapRevival"

// :hapkit is the player's API in pure Kotlin (no Android), so it is tested on the JVM.
// :app is the Compose remote built on it.
include(":hapkit", ":app")
