pipeline {
    agent { label 'Ubuntu' }

    parameters {
        // Path to the AP support bundle on the Jenkins agent
        string(name: 'BUNDLE_PATH', description: 'Absolute path to the AP support bundle on the agent (e.g. /home/jenkins/bundles/ap-bundle.tar.bz2)')
        string(name: 'ORG_ID',      description: 'Target Mist organisation UUID')
        string(name: 'SITE_ID',     defaultValue: '', description: 'Target site UUID (optional)')
        choice(name: 'REGION',      choices: ['global', 'eu', 'gc1'], description: 'Mist cloud region')
        booleanParam(name: 'DRY_RUN', defaultValue: true, description: 'Dry-run: preview config without making API calls')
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
                            --bundle       "${params.BUNDLE_PATH}" \
                            --secrets-file preksha_secrets.yaml \
                            --org-id       "${params.ORG_ID}" \
                            --region       "${params.REGION}" \
                            --log-dir      logs \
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
