import { Component, type ErrorInfo, type ReactNode } from "react";
import { Alert, Button } from "./ui";

interface ErrorBoundaryProps {
  children: ReactNode;
  onResetHome?: () => void;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error?.message || "Something went wrong while displaying this screen.",
    };
  }

  override componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error details handled safely in boundary UI without leaking raw stack traces.
  }

  private handleReturnHome = () => {
    this.setState({ hasError: false, message: "" });
    this.props.onResetHome?.();
    if (typeof window !== "undefined") {
      window.location.hash = "#/home";
    }
  };

  override render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <main
        id="main-content"
        tabIndex={-1}
        style={{ padding: "24px", maxWidth: "760px", margin: "32px auto" }}
      >
        <Alert
          variant="error"
          title="AutoCore ran into a display error"
          actions={
            <>
              <Button variant="primary" onClick={this.handleReturnHome}>
                Return to Home
              </Button>
              <Button
                variant="secondary"
                onClick={() => {
                  if (typeof window !== "undefined") window.location.reload();
                }}
              >
                Reload page
              </Button>
            </>
          }
        >
          <p>{this.state.message}</p>
          <p>Your saved plans and data remain safe on the local server.</p>
        </Alert>
      </main>
    );
  }
}
