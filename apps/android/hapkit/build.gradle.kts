import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.jvm)
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions {
        jvmTarget.set(JvmTarget.JVM_17)
    }
}

dependencies {
    api(libs.kotlinx.coroutines.core)
    api(libs.kotlinx.serialization.json)

    testImplementation(libs.kotlin.test.junit)
    testImplementation(libs.junit)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.sqlite.jdbc)
}

tasks.test {
    // The integration test starts tools/mock_hap.py from the repository; the live test
    // reads HAP_LIVE_IP. Both are skipped when what they need is absent.
    systemProperty("hap.repoRoot", rootDir.resolve("../..").canonicalPath)
    environment("HAP_LIVE_IP", System.getenv("HAP_LIVE_IP") ?: "")
    testLogging {
        events("passed", "skipped", "failed")
        showStandardStreams = false
    }
}
