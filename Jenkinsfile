// Delivery pipeline: test -> build -> push -> migrate -> deploy -> smoke (-> nightly eval).
// Setup (Jenkins in Docker, credentials ghcr-token + kubeconfig-minikube): jenkins/README.md.
// Every stage calls scripts/*.sh, which auto-discover services/*/ and jobs/*/.
pipeline {
  agent any

  parameters {
    booleanParam(name: 'SKIP_TESTS', defaultValue: false, description: 'Skip the unit-test stage (it runs in a python:3.12 container)')
    booleanParam(name: 'RUN_EVAL', defaultValue: false, description: 'Run the evaluation stage now (normally only on the nightly timer)')
  }

  triggers {
    pollSCM('H/2 * * * *')
    cron('H 2 * * *')
  }

  options {
    timestamps()
    disableConcurrentBuilds()
    skipDefaultCheckout(true)
    buildDiscarder(logRotator(numToKeepStr: '20'))
    timeout(time: 120, unit: 'MINUTES')
  }

  environment {
    REGISTRY = 'ghcr.io/abdullah-netiz'
    NAMESPACE = 'idea-validator'
    PYTHON_IMAGE = 'python:3.12.8-slim'
  }

  stages {
    stage('Checkout') {
      steps {
        script {
          def scmVars = checkout scm
          env.TAG = (scmVars.GIT_COMMIT ?: sh(script: 'git rev-parse HEAD', returnStdout: true).trim()).take(7)
        }
        // state of a previous build must never be rolled back by this one
        sh 'rm -f .deploy-state'
        echo "TAG=${env.TAG}"
      }
    }

    stage('Unit tests') {
      when { expression { return !params.SKIP_TESTS } }
      steps {
        // Jenkins runs in a container without Python 3.12: run the suites in a throwaway
        // python container that shares this container's volumes (same workspace path).
        sh '''
          docker run --rm --volumes-from "$(hostname)" -w "$WORKSPACE" \
            -u "$(id -u):$(id -g)" -e HOME=/tmp -e TRACE_SINK=stdout \
            "$PYTHON_IMAGE" bash scripts/test_all.sh --install
        '''
      }
    }

    stage('Build') {
      steps {
        sh 'bash scripts/build_images.sh "$TAG"'
      }
    }

    stage('Push') {
      steps {
        withCredentials([usernamePassword(credentialsId: 'ghcr-token', usernameVariable: 'GHCR_USER', passwordVariable: 'GHCR_TOKEN')]) {
          sh '''
            echo "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin
            bash scripts/push_images.sh "$TAG"
          '''
        }
      }
      post {
        always { sh 'docker logout ghcr.io || true' }
      }
    }

    stage('Migrate') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-minikube', variable: 'KUBECONFIG')]) {
          sh '''
            bash scripts/sync_k8s_config.sh
            bash scripts/apply_k8s.sh "$TAG"
            bash scripts/run_migrations.sh "$TAG"
          '''
        }
      }
    }

    stage('Deploy') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-minikube', variable: 'KUBECONFIG')]) {
          sh 'bash scripts/deploy.sh "$TAG"'
        }
      }
    }

    stage('Smoke') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-minikube', variable: 'KUBECONFIG')]) {
          sh 'bash scripts/smoke_test.sh'
        }
      }
    }

    stage('Nightly eval') {
      when {
        anyOf {
          triggeredBy 'TimerTrigger'
          expression { return params.RUN_EVAL }
        }
      }
      steps {
        withCredentials([file(credentialsId: 'kubeconfig-minikube', variable: 'KUBECONFIG')]) {
          sh 'bash scripts/run_eval.sh "$TAG"'
        }
        // check_eval.sh needs Python (stdlib only): run it in the python container
        sh '''
          docker run --rm --volumes-from "$(hostname)" -w "$WORKSPACE" \
            -u "$(id -u):$(id -g)" -e HOME=/tmp \
            "$PYTHON_IMAGE" bash scripts/check_eval.sh --latest "eval/results/eval-$TAG.json"
        '''
      }
    }
  }

  post {
    success {
      echo "Deployed ${env.TAG} to namespace ${env.NAMESPACE}"
    }
    failure {
      script {
        try {
          withCredentials([file(credentialsId: 'kubeconfig-minikube', variable: 'KUBECONFIG')]) {
            sh '''
              if [ -s .deploy-state ]; then
                bash scripts/rollback.sh
              else
                echo "nothing was deployed by this build: no rollback needed"
              fi
            '''
          }
        } catch (err) {
          echo "rollback step failed: ${err}"
        }
      }
      echo 'Pipeline failed, nothing promoted'
    }
    always {
      archiveArtifacts artifacts: 'eval/results/**', allowEmptyArchive: true
    }
  }
}
