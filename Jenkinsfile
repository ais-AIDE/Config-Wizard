pipeline {
    agent { label 'ANUSHA_J' }

    parameters {
        string(name: 'BUNDLE_NAME',    defaultValue: 'bundle.tar.bz2', description: 'Bundle filename inside bundles/ folder')
        string(name: 'SECRETS_NAME',   defaultValue: 'preksha_secrets.yaml', description: 'Secrets filename inside secrets/ folder')
        string(name: 'MIST_API_TOKEN', description: 'Mist API token for the target org')
        string(name: 'ORG_ID',         description: 'Target Mist organisation UUID')
        string(name: 'SITE_ID',        defaultValue: '', description: 'Target site UUID (optional)')
        choice(name: 'REGION',         choices: ['global', 'eu', 'gc1'], description: 'Mist cloud region')
        booleanParam(name: 'DRY_RUN',  defaultValue: true, description: 'Dry-run: preview config without making API calls')
    }

    stages {
        stage('Checkout') {
            steps {
                checkout scm
            }
        }

        stage('Install dependencies') {
            steps {
                sh '''
                    python3 -m venv .venv
                    .venv/bin/pip install --upgrade pip --quiet
                    .venv/bin/pip install -r requirements.txt --quiet
                '''
            }
        }

        stage('Run AP Replicator') {
            steps {
                script {
                    def siteArg = params.SITE_ID?.trim() ? "--site-id \"${params.SITE_ID}\"" : ''
                    def dryRun  = params.DRY_RUN ? '--dry-run' : ''
                    sh """
                        .venv/bin/python main.py \
                            --bundle       "bundles/${params.BUNDLE_NAME}" \
                            --secrets-file "secrets/${params.SECRETS_NAME}" \
                            --token        "${params.MIST_API_TOKEN}" \
                            --org-id       "${params.ORG_ID}" \
                            --region       "${params.REGION}" \
                            --log-dir      logs \
                            --html-report-path logs/wlan_feature_report.html \
                            --report \
                            --non-interactive \
                            ${siteArg} ${dryRun}
                    """
                }
            }
        }
    }

    post {
        always {
            script {
                if (fileExists('logs/wlan_feature_report.html')) {
                    try {
                        publishHTML(target: [
                            reportDir: 'logs',
                            reportFiles: 'wlan_feature_report.html',
                            reportName: 'WLAN Feature Report',
                            reportTitles: 'WLAN Feature Report',
                            keepAll: true,
                            alwaysLinkToLastBuild: true,
                            allowMissing: true
                        ])
                    } catch (Exception err) {
                        echo "HTML publish skipped (plugin missing or publish failed): ${err.message}"
                    }
                } else {
                    echo 'HTML report not found at logs/wlan_feature_report.html'
                }
            }
            archiveArtifacts artifacts: 'logs/**', allowEmptyArchive: true
        }
        success {
            echo 'AP Replicator completed successfully.'
        }
        failure {
            echo 'AP Replicator failed. Check logs above.'
        }
    }
}
